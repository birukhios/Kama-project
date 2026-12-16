"""Raw listings (data/listings_raw.csv or hand-collected rows) -> clean frame for training and the site.

Each rule is explainable, and the number of rows it removes is kept in df.attrs["quality"]:
0. not_local: sources whose prices are not local asking prices. cargebeya.com (checked 2026-12-16): its 2019
   import ads quote dollar-converted prices without duty (30-60% of the same cars elsewhere), deposits and
   placeholders, so its rows stay in the raw file but are left out.
1. no_year / no_price: age or price unknown.
2. bad_year: year made before 1980, more than a year after the post, or before the model existed
   (a 2019 "Seagull" is a typo: the Seagull launched in 2023).
3. zero_shift: a car priced almost exactly 10x or 100x the same model, listing year and age band on other
   sources (else the same model a year either side) is divided back (some automatic posts add one or two
   zeros: "ETB 125000000" for a 1999 Yaris). Run twice, the second time against corrected prices.
   placeholder: one source using the exact same non-round price for 5+ different models (CarGebeya import ads show
   291,197 birr, i.e. $10,000 at the 2019 rate, for a Prado and a Land Cruiser alike) is not an asking price.
   Then price_bounds: cars outside 150k to 80M birr (a misread number, a deposit, or a monthly payment).
4. crosspost: the same model, year, exact price and mileage (to the nearest 1,000 km, when given) posted
   again within 45 days, on any channel. Brokers post one car to many channels; it counts once.
5. outlier: robust z-score on log price within model x age band x listing year (median and MAD, 8+
   listings). Dropped when |z| > 3.5. Cars with an unknown model use family x age band x year, |z| > 4.5.
6. bad_km: mileage above 1,000,000 km is cleared (kept as unknown), not dropped.
Then: birr -> USD at the official rate (fx_birr_per_usd) and at the parallel-market rate
(fx_parallel_birr_per_usd), and a new-price stand-in for the valuation model.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .parse import KM_PER_HOUR, MODEL_ALIASES, MODELS
from .telegram import CONFIG, OUT

# First model year sold, so impossible years are caught. Only models where it matters.
FIRST_YEAR = {"seagull": 2023, "dolphin": 2021, "atto 3": 2022, "yuan": 2021, "song plus": 2020, "id.4": 2020,
              "id.6": 2021, "leopard": 2023, "ioniq": 2016, "c-hr": 2016, "creta": 2015, "spresso": 2019, "dzire": 2008}
CAR_MIN, CAR_MAX = 150_000, 80_000_000
NOT_LOCAL = {"cargebeya.com"}


def _fx(month: str, table: dict) -> float | None:
    if not table:
        return None
    keys = sorted(table)
    earlier = [k for k in keys if k <= month]
    return float(table[earlier[-1] if earlier else keys[0]])


def _robust_z(logp: pd.Series, keys: list, min_n: int) -> pd.Series:
    g = logp.groupby(keys, observed=True)
    med = g.transform("median")
    mad = (logp - med).abs().groupby(keys, observed=True).transform("median")
    n = g.transform("size")
    z = (logp - med) / (1.4826 * mad.clip(lower=0.05))
    return z.where(n >= min_n, 0.0)


def _zero_shift(cars: pd.DataFrame, min_n: int = 5) -> pd.Series:
    """Divide prices that sit at ~10x or ~100x what other sources ask for the same model, listing year and age."""
    price = cars["price_birr"].astype(float).copy()
    src = cars["url_or_note"].astype(str).str.extract(r"^(?:t\.me/)?([^/]+)")[0].fillna(cars["source"].astype(str))
    age = (cars["listed_year"] - cars["year_made"].astype(int)).clip(0, 40)
    band = pd.cut(age, [-1, 2, 5, 8, 12, 40]).astype(str)
    known = cars["model"] != "unknown"
    for s in src[known].unique():
        mine, other = known & (src == s), known & (src != s)
        o_all = cars[other].assign(band=band[other])
        # Last fallback: other sources in the year before, the same year and the year after.
        near = pd.concat([o_all.assign(listed_year=o_all["listed_year"] + d) for d in (-1, 0, 1)])
        for keys, o in ((["model", "listed_year", "band"], o_all), (["model", "listed_year"], o_all), (["model", "listed_year"], near)):
            g = o.groupby(keys)["price_birr"].agg(["median", "size"])
            g = g[g["size"] >= min_n]["median"]
            m = cars[mine].assign(band=band[mine])
            ref = pd.Series(pd.MultiIndex.from_frame(m[keys]).map(g.to_dict().get), index=m.index, dtype=float)
            r = price[m.index] / ref
            untouched = price[m.index] == cars.loc[m.index, "price_birr"]
            for k in (100, 10):
                hit = r.between(k * 0.6, k * 1.6) & untouched
                price.loc[hit[hit].index] = price[hit[hit].index] / k
                untouched &= ~hit
    return price


def clean(raw: pd.DataFrame, config: dict) -> pd.DataFrame:
    q: dict[str, int] = {"raw": len(raw)}
    df = raw.copy()
    df["date_seen"] = pd.to_datetime(df["date_seen"])
    df["listed_year"] = df["date_seen"].dt.year
    for col, default in (("model", "unknown"), ("powertrain", "fuel"), ("source", ""), ("url_or_note", "")):
        if col not in df:
            df[col] = default
    # The model decides the brand ("Dolphin" is BYD even if the post also mentions Toyota).
    inv = {v: k for k, v in MODEL_ALIASES.items()}
    df["brand"] = [MODELS.get(m, MODELS.get(inv.get(m, ""), b)) if m != "unknown" else b
                   for m, b in zip(df["model"], df["brand"], strict=True)]

    def drop(mask: pd.Series, reason: str) -> None:
        nonlocal df
        q[reason] = int(mask.sum())
        df = df[~mask]

    drop(df["source"].astype(str).isin(NOT_LOCAL), "not_local")
    drop(df["price_birr"].isna(), "no_price")
    drop(df["year_made"].isna(), "no_year")
    y = df["year_made"].astype(int)
    first = df["model"].map(FIRST_YEAR).fillna(1980)
    drop((y < 1980) | (y > df["listed_year"] + 1) | (y < first), "bad_year")
    car = df["family"] == "car"
    fixed = _zero_shift(df[car])
    fixed = _zero_shift(df[car].assign(price_birr=fixed)).where(lambda x: x != fixed, fixed)
    q["zero_shift"] = int((fixed != df.loc[car, "price_birr"]).sum())
    df.loc[car, "price_birr"] = fixed
    src = df["url_or_note"].astype(str).str.extract(r"^(?:t\.me/)?([^/]+)")[0]
    n_models = df[car].groupby([src[car], df.loc[car, "price_birr"]])["model"].transform("nunique")
    odd = df["price_birr"] % 1000 != 0  # round prices (1,500,000) are naturally shared; 291,197 is not
    drop(car & odd & n_models.reindex(df.index, fill_value=0).ge(5), "placeholder")
    drop(car & ((df["price_birr"] < CAR_MIN) | (df["price_birr"] > CAR_MAX)), "price_bounds")
    df["age"] = (df["listed_year"] - df["year_made"].astype(int)).clip(0, 40)

    df = df.sort_values("date_seen")
    key = [df["family"], df["model"], df["year_made"], df["price_birr"], (df["hours"] * KM_PER_HOUR / 1000).round().fillna(-1)]
    gap = df.groupby(key)["date_seen"].diff().dt.days
    drop(gap.notna() & (gap <= 45), "crosspost")

    band = pd.cut(df["age"], [-1, 2, 5, 8, 12, 40])
    logp = np.log(df["price_birr"])
    z_model = _robust_z(logp, [df["model"], band, df["listed_year"]], 8)
    z_family = _robust_z(logp, [df["family"], band, df["listed_year"]], 20)
    known = df["model"] != "unknown"
    # Small age bands (<8 posts) get no z above, so also check against the whole model in that listing year:
    # a 56M-birr Vitz is a typo or a misread number whatever its age.
    z_wide = _robust_z(logp, [df["model"], df["listed_year"]], 15)
    drop((known & ((z_model.abs() > 3.5) | (z_wide.abs() > 4.5))) | (~known & (z_family.abs() > 4.5)), "outlier")

    big_km = df["hours"] * KM_PER_HOUR > 1_000_000
    q["bad_km"] = int(big_km.sum())
    df.loc[big_km, "hours"] = np.nan

    fx = config.get("fx_birr_per_usd") or {}
    if not fx:
        raise ValueError("fill fx_birr_per_usd in config/listings.yaml (birr per USD by YYYY-MM) before training")
    months = df["date_seen"].dt.strftime("%Y-%m")
    df["fx_rate"] = months.map(lambda m: _fx(m, fx))
    df["price_usd"] = df["price_birr"] / df["fx_rate"]
    par = config.get("fx_parallel_birr_per_usd") or fx
    df["fx_parallel"] = months.map(lambda m: _fx(m, par))
    df["price_usd_parallel"] = df["price_birr"] / df["fx_parallel"]

    given = config.get("new_price_usd") or {}
    # New price per listing year too, so pre- and post-float cars are compared with their own era's new price.
    yng = df[df["age"] <= 1]
    young_yr = yng.groupby(["family", "brand", "listed_year"])["price_usd"].agg(q90=lambda v: v.quantile(0.9), n="size")
    young_yr = young_yr[young_yr["n"] >= 10]["q90"]
    young = yng.groupby(["family", "brand"])["price_usd"].quantile(0.9)
    fam_young = yng.groupby("family")["price_usd"].quantile(0.9)

    def new_price(r):
        for k in (f"{r.family}/{r.brand}", r.family):
            if k in given:
                return float(given[k]), "config"
        if (r.family, r.brand, r.listed_year) in young_yr.index:
            return float(young_yr[(r.family, r.brand, r.listed_year)]), "young_listings_same_year"
        if (r.family, r.brand) in young.index:
            return float(young[(r.family, r.brand)]), "young_listings"
        if r.family in fam_young.index:
            return float(fam_young[r.family]), "young_listings_family"
        return None, "none"

    if len(df):
        np_ = df.apply(new_price, axis=1, result_type="expand")
        df["new_price_usd"], df["new_price_basis"] = np_[0], np_[1]
    else:
        df["new_price_usd"], df["new_price_basis"] = [], []
    df["hours"] = df["hours"].fillna(df.groupby("family")["hours"].transform("median")).fillna(0)
    df["origin"] = df["brand"].map(lambda b: "cn_in" if b in {"sany", "xcmg", "liugong", "sinotruk", "byd"}
                                   else "unknown" if b == "unknown" else "eu_jp")
    q["no_new_price"] = int(df["new_price_usd"].isna().sum())
    df = df.dropna(subset=["new_price_usd"])
    q["clean"] = len(df)
    extra = [c for c in ("trim", "imported_from", "features") if c in df.columns]
    out = df[[*extra, "family", "brand", "model", "powertrain", "listed_year", "age", "hours", "origin", "condition", "region",
              "source", "price_birr", "fx_rate", "price_usd", "fx_parallel", "price_usd_parallel", "new_price_usd",
              "new_price_basis", "date_seen", "url_or_note"]].copy()
    out.attrs["quality"] = q
    return out


def load(path: Path = OUT, config_path: Path = CONFIG) -> pd.DataFrame:
    from .features import fill as fill_features
    from .mekina import fill
    from .options import fill as fill_options
    from .retag import fill as fill_powertrain
    return clean(fill_features(fill_options(fill_powertrain(fill(pd.read_csv(path))))), yaml.safe_load(config_path.read_text()) or {})
