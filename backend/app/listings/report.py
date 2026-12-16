"""Aggregate collected listings into web/market/data.json for the market website.

Only aggregates leave this script: no post text, links, sellers or single listings.

    python -m app.listings.report

Method, each part explainable:
- Same-car price index: every listing is divided by the median price of its cell (car model x age band)
  over the whole period; the monthly median of that ratio tracks what the SAME kind of car costs over
  time, so a month full of Land Cruisers does not look like a price jump. Base: first full year = 100.
- Depreciation by age: last 12 months only (one exchange-rate regime), birr price by age for each model,
  shown as % of that model's price at its youngest age with 8+ listings (base_age).
- Yearly value loss: fit log(price) = a - k*age per model on the same recent data; k is the yearly loss.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import news
from .clean import load

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "web" / "market" / "data.json"
AGE_BANDS = [-1, 2, 5, 8, 12, 40]
AGE_LABELS = ["0-2", "3-5", "6-8", "9-12", "13+"]
MIN_MODEL_ROWS = 30


# Maker's home country and region, so buyers can compare Japanese, Korean, Chinese, European and US cars.
MAKER = {
    "toyota": "Japan", "suzuki": "Japan", "nissan": "Japan", "mitsubishi": "Japan", "honda": "Japan", "mazda": "Japan",
    "isuzu": "Japan", "daihatsu": "Japan", "subaru": "Japan", "lexus": "Japan",
    "hyundai": "South Korea", "kia": "South Korea",
    "byd": "China", "geely": "China", "chery": "China", "changan": "China", "jetour": "China", "great wall": "China",
    "haval": "China", "dongfeng": "China", "jac": "China", "faw": "China", "bestune": "China", "lifan": "China",
    "mg": "China", "gac": "China", "hongqi": "China", "xpeng": "China", "nio": "China", "li auto": "China",
    "aito": "China", "seres": "China", "deepal": "China", "avatr": "China", "voyah": "China", "lynk": "China",
    "jaecoo": "China", "omoda": "China", "exeed": "China", "kaiyi": "China", "baic": "China", "foton": "China",
    "haima": "China", "skywell": "China", "maxus": "China", "higer": "China", "leapmotor": "China", "neta": "China",
    "buick": "United States", "iveco": "Italy", "skoda": "Czechia", "porsche": "Germany", "infiniti": "Japan",
    "cadillac": "United States", "dodge": "United States", "gmc": "United States", "tata": "India",
    "mahindra": "India", "proton": "Malaysia", "sinotruk": "China", "karry": "China", "wuling": "China", "zeekr": "China",
    "volkswagen": "Germany", "mercedes": "Germany", "bmw": "Germany", "audi": "Germany", "opel": "Germany",
    "peugeot": "France", "renault": "France", "volvo": "Sweden", "land rover": "United Kingdom", "fiat": "Italy",
    "ford": "United States", "tesla": "United States", "jeep": "United States", "chevrolet": "United States",
}
REGION = {"Japan": "Japan", "South Korea": "Korea", "China": "China", "United States": "USA", "India": "Other",
          "Malaysia": "Other"}


def region_of(brand: str) -> str:
    c = MAKER.get(brand)
    return "Other" if c is None else REGION.get(c, "Europe")


def _r(x, n=0):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def model_stats(known: pd.DataFrame, recent: pd.DataFrame, min_rows: int, min_recent: int) -> list[dict]:
    models = []
    for model, g in known.groupby("model"):
        rg = recent[recent["model"] == model]
        if len(g) < min_rows or len(rg) < min_recent:
            continue
        pts = []
        for age in range(0, 36):  # Vitz, Corolla etc. are mostly sold at 20-30 years old
            v = rg.loc[rg["age"].between(age - 1, age + 1), "price_birr"]
            if len(v) >= 8:
                pts.append((age, float(v.median()), int(len(v))))
        # 100% = the youngest age with enough listings (many models are only imported used).
        base_age, base_birr = (pts[0][0], pts[0][1]) if pts else (None, None)
        curve = [{"age": a, "pct": _r(b / base_birr * 100), "birr": _r(b, -3), "n": n} for a, b, n in pts]
        k = None
        if rg["age"].nunique() >= 4:
            slope = np.polyfit(rg["age"], np.log(rg["price_birr"]), 1)[0]
            k = float(1 - np.exp(slope))
        yearly = g.assign(y=g["date_seen"].dt.year).groupby("y").agg(
            birr=("r_birr", "median"), usd=("r_usd", "median"), par=("r_par", "median"), n=("r_birr", "size"),
            med=("price_birr", "median"), med_usd=("price_usd", "median"), med_par=("price_usd_parallel", "median"))
        yearly = yearly[yearly["n"] >= 10]
        gy = g.assign(ym=g["listed_year"] - g["age"])
        grid = gy.groupby(["ym", "listed_year"])["price_birr"].agg(["size", "median"])
        grid = grid[grid["size"] >= 3]
        brand = g["brand"].mode().iat[0]

        def breakdown(col: str, g=g) -> list[dict]:
            # Price for each option level / import country the posts name; rare labels (<3 posts) are left out.
            if col not in g.columns:
                return []
            k = g[g[col].fillna("") != ""].groupby(col)["price_birr"].agg(["size", "median", lambda x: x.quantile(.25),
                                                                        lambda x: x.quantile(.75)])
            k.columns = ["n", "med", "p25", "p75"]
            k = k[k["n"] >= 3].sort_values("n", ascending=False)
            return [{"label": i, "n": int(r.n), "median_birr": _r(r.med, -3), "p25": _r(r.p25, -3), "p75": _r(r.p75, -3),
                     "median_age": _r(g.loc[g[col] == i, "age"].median())} for i, r in k.iterrows()]
        models.append({
            "trims": breakdown("trim"), "imported": breakdown("imported_from"),
            "options_known": int((g.get("trim", pd.Series(dtype=str)).fillna("") != "").sum()),
            "model": model, "brand": brand, "country": MAKER.get(brand), "region": region_of(brand),
            "powertrain": g["powertrain"].mode().iat[0],
            "n": int(len(g)), "n_recent": int(len(rg)),
            "median_birr": _r(rg["price_birr"].median(), -3), "median_age": _r(rg["age"].median()),
            "yearly_loss_pct": _r(k * 100, 1) if k is not None else None,
            "base_age": base_age,
            "five_year_pct": next((p["pct"] for p in curve if base_age is not None and p["age"] == base_age + 5), None),
            "curve": curve,
            "by_year": [{"year": int(y), "birr": _r(r.birr * 100), "usd": _r(r.usd * 100), "par": _r(r.par * 100),
                         "n": int(r.n), "median_birr": _r(r.med, -3), "median_usd": _r(r.med_usd, -1),
                         "median_par": _r(r.med_par, -1)} for y, r in yearly.iterrows()],
            # Median asking price for each year made (rows) in each listing year (columns): all 7 years.
            "grid": [{"made": int(a), "listed": int(b), "n": int(r["size"]), "median_birr": _r(r["median"], -3)}
                     for (a, b), r in grid.iterrows()],
        })
    models.sort(key=lambda m: -m["n"])
    return models


def feature_premiums(known: pd.DataFrame) -> tuple[list[dict], dict[str, list[dict]]]:
    """How much more a car asks when its post names a feature, against the same model, listing year and age.

    Each post's price is divided by the median of its peers (same model, listing year, age band), so a sunroof
    on a cheap Vitz and on a Land Cruiser count the same way. Premium = median ratio with the feature vs without.
    """
    if "features" not in known.columns or not (known["features"].fillna("") != "").any():
        return [], {}
    k = known.copy()
    peers = [k["model"], k["listed_year"], pd.cut(k["age"], [-1, 2, 5, 8, 12, 40])]
    k["rel"] = k["price_birr"] / k.groupby(peers, observed=True)["price_birr"].transform("median")
    k["peer_n"] = k.groupby(peers, observed=True)["price_birr"].transform("size")
    k = k[k["peer_n"] >= 5]
    feats = k["features"].fillna("").str.split("|")
    names = sorted({f for fs in feats for f in fs if f})

    def prem(rows: pd.DataFrame, has: pd.Series) -> dict | None:
        w, wo = rows.loc[has, "rel"], rows.loc[~has, "rel"]
        if len(w) < 8 or len(wo) < 8:
            return None
        return {"premium_pct": _r((w.median() / wo.median() - 1) * 100, 1), "n": int(len(w)), "share_pct": _r(len(w) / len(rows) * 100, 1)}

    market = []
    for f in names:
        has = feats.apply(lambda fs, f=f: f in fs)
        if (r := prem(k, has)):
            market.append({"feature": f, **r})
    market.sort(key=lambda r: -r["n"])
    per_model: dict[str, list[dict]] = {}
    for model, g in k.groupby("model"):
        gf = g["features"].fillna("").str.split("|")
        rows = []
        for f in names:
            has = gf.apply(lambda fs, f=f: f in fs)
            if (r := prem(g, has)):
                rows.append({"feature": f, **r})
        if rows:
            per_model[model] = sorted(rows, key=lambda r: -r["n"])
    return market, per_model


def brand_stats(known: pd.DataFrame, recent: pd.DataFrame, models: list[dict]) -> list[dict]:
    """One row per car company: how much choice, typical price, value-keeping, trend, top models, where made."""
    out = []
    for brand, g in known.groupby("brand"):
        rg = recent[recent["brand"] == brand]
        if len(g) < 30:
            continue
        ms = [m for m in models if m["brand"] == brand]
        losses = [(m["yearly_loss_pct"], m["n_recent"]) for m in ms if m["yearly_loss_pct"] is not None and m["n_recent"]]
        yearly = g.groupby(g["date_seen"].dt.year)["price_usd_parallel"].median()
        yearly = yearly[g.groupby(g["date_seen"].dt.year).size() >= 20]
        pt = rg["powertrain"].value_counts(normalize=True)
        out.append({
            "brand": brand, "country": MAKER.get(brand), "region": region_of(brand),
            "n": int(len(g)), "n_recent": int(len(rg)), "models": int(g["model"].nunique()),
            "median_birr": _r(rg["price_birr"].median(), -3) if len(rg) else None,
            "median_age": _r(rg["age"].median()) if len(rg) else None,
            "yearly_loss_pct": _r(sum(a * b for a, b in losses) / sum(b for _, b in losses), 1) if losses else None,
            "usd_by_year": [{"year": int(y), "median_par": _r(v, -1)} for y, v in yearly.items()],
            "powertrain": {k: _r(v * 100) for k, v in pt.items()},
            "new_share_pct": _r((rg["condition"] == "new").mean() * 100) if len(rg) else None,
            "top_models": [{"model": m, "n": int(n)} for m, n in rg["model"].value_counts().head(6).items()],
        })
    out.sort(key=lambda b: -b["n_recent"])
    return out


def _price_model(d: pd.DataFrame) -> dict | None:
    from .car_model import site_table
    try:
        return site_table(d)
    except Exception as e:  # a stale or broken model file must not stop the site rebuild
        print("price model skipped:", e)
        return None


def lineup() -> dict[str, list[dict]]:
    """Every model the parser knows, by maker: the company's range as sold in Ethiopia, seen on the market or not."""
    from .parse import ELECTRIC_MODELS, MODEL_ALIASES, MODELS, PLUGIN_MODELS
    out: dict[str, list[dict]] = {}
    seen: dict[str, str] = {}
    for model in sorted(MODELS, key=lambda m: -m.count(" ")):  # "land cruiser" wins over "landcruiser"
        key = model.replace(" ", "").replace("-", "")
        if model in MODEL_ALIASES or key in seen:
            continue
        seen[key] = model
    for model, brand in MODELS.items():
        if seen.get(model.replace(" ", "").replace("-", "")) != model:
            continue
        pt = "electric" if model in ELECTRIC_MODELS else "plugin" if model in PLUGIN_MODELS else None
        out.setdefault(brand, []).append({"model": model, "pt": pt})
    return {b: sorted(v, key=lambda r: r["model"]) for b, v in out.items()}


def build(d: pd.DataFrame) -> dict:
    c = d[d["family"] == "car"].copy()
    c["band"] = pd.cut(c["age"], AGE_BANDS, labels=AGE_LABELS)
    c["month"] = c["date_seen"].dt.to_period("M").astype(str)
    known = c[c["model"] != "unknown"].copy()

    # Same-car index.
    cell = known.groupby(["model", "band"], observed=True)
    known["r_birr"] = known["price_birr"] / cell["price_birr"].transform("median")
    known["r_usd"] = known["price_usd"] / cell["price_usd"].transform("median")
    known["r_par"] = known["price_usd_parallel"] / cell["price_usd_parallel"].transform("median")
    monthly = known.groupby("month").agg(n=("r_birr", "size"), birr=("r_birr", "median"), usd=("r_usd", "median"),
                                         par=("r_par", "median"))
    monthly = monthly[monthly["n"] >= 30]
    # 3-month rolling median: one thin month (e.g. a channel's first weeks) must not draw a spike.
    for k in ("birr", "usd", "par"):
        monthly[k] = monthly[k].rolling(3, center=True, min_periods=1).median()
    base = monthly[monthly.index.str[:4] == monthly.index[0][:4]]
    monthly["birr"] = monthly["birr"] / base["birr"].median() * 100
    monthly["usd"] = monthly["usd"] / base["usd"].median() * 100
    monthly["par"] = monthly["par"] / base["par"].median() * 100
    raw_med = c.groupby("month")["price_birr"].median()

    recent = c[c["date_seen"] >= c["date_seen"].max() - pd.Timedelta(days=365)]
    models = model_stats(known, recent, MIN_MODEL_ROWS, 0)
    features, model_features = feature_premiums(known)
    for m in models:
        m["features"] = model_features.get(m["model"], [])
    brands = brand_stats(known, recent, models)
    by_pt = {}
    for pt in ("fuel", "hybrid", "plugin", "electric"):
        cp, rp = c[c["powertrain"] == pt], recent[recent["powertrain"] == pt]
        by_pt[pt] = {
            "n": int(len(cp)), "n_recent": int(len(rp)),
            "median_birr": _r(rp["price_birr"].median(), -3), "median_age": _r(rp["age"].median()),
            "models": model_stats(known[known["powertrain"] == pt], rp, 40, 15),
            "brands": [{"brand": b, "n": int(n)} for b, n in cp["brand"].value_counts().items() if b != "unknown"][:8],
            "by_year": [{"year": int(y), "n": int(n), "median_birr": _r(v, -3)} for y, (n, v) in
                        cp.groupby(cp["date_seen"].dt.year)["price_birr"].agg(["size", "median"]).iterrows()],
        }
    known["region"] = known["brand"].map(region_of)
    regions = {}
    for rg_name, g in known.groupby("region"):
        if len(g) < 100:
            continue
        rr = recent[recent["brand"].map(region_of) == rg_name]
        yr = g.groupby(g["date_seen"].dt.year).agg(n=("r_birr", "size"), birr=("r_birr", "median"),
                                                   usd=("r_usd", "median"), par=("r_par", "median"))
        yr = yr[yr["n"] >= 20]
        k = None
        if len(rr) >= 40 and rr["age"].nunique() >= 4:
            k = float(1 - np.exp(np.polyfit(rr["age"], np.log(rr["price_birr"]), 1)[0]))
        regions[rg_name] = {
            "n": int(len(g)), "n_recent": int(len(rr)), "median_birr": _r(rr["price_birr"].median(), -3),
            "median_age": _r(rr["age"].median()), "yearly_loss_pct": _r(k * 100, 1) if k is not None else None,
            "brands": [{"brand": b, "n": int(n)} for b, n in g["brand"].value_counts().items()][:6],
            # 100 = each model's typical price over all years, so regions with different cars compare fairly.
            "by_year": [{"year": int(y), "n": int(r.n), "birr": _r(r.birr * 100), "usd": _r(r.usd * 100),
                         "par": _r(r.par * 100)} for y, r in yr.iterrows()],
        }
    # New vs old: "new" = says brand new / 0 km or is 0-1 years old.
    seg = np.select([(c["condition"] == "new") | (c["age"] <= 1), c["age"] <= 5, c["age"] <= 12],
                    ["new", "nearly_new", "used"], "old")
    c["segment"] = seg
    recent_seg = c.loc[recent.index, "segment"]
    segments = {}
    for sg in ("new", "nearly_new", "used", "old"):
        g, rg = c[c["segment"] == sg], recent[recent_seg == sg]
        yr = g.groupby(g["date_seen"].dt.year).agg(n=("price_birr", "size"), birr=("price_birr", "median"),
                                                   usd=("price_usd", "median"), par=("price_usd_parallel", "median"))
        segments[sg] = {
            "n": int(len(g)), "n_recent": int(len(rg)), "median_birr": _r(rg["price_birr"].median(), -3),
            "median_age": _r(rg["age"].median()),
            "powertrain": {k: int(v) for k, v in rg["powertrain"].value_counts().items()},
            "models": [{"model": m, "n": int(n), "median_birr": _r(rg.loc[rg["model"] == m, "price_birr"].median(), -3)}
                       for m, n in rg.loc[rg["model"] != "unknown", "model"].value_counts().head(8).items()],
            "by_year": [{"year": int(y), "n": int(r.n), "birr": _r(r.birr, -3), "usd": _r(r.usd, -1), "par": _r(r.par, -1)}
                        for y, r in yr[yr["n"] >= 10].iterrows()],
        }
    # New arrivals: models first posted in the last 2 years (new imports, mostly Chinese EVs and plug-ins).
    last = c["date_seen"].max()
    first = known.groupby("model")["date_seen"].min()
    new_arrivals = []
    for model in first[first >= last - pd.Timedelta(days=730)].index:
        g = known[known["model"] == model]
        if len(g) < 5:
            continue
        mo = g.groupby(g["date_seen"].dt.to_period("M").astype(str))["price_birr"].agg(["size", "median"])
        new_arrivals.append({
            "model": model, "brand": g["brand"].mode().iat[0], "country": MAKER.get(g["brand"].mode().iat[0]),
            "powertrain": g["powertrain"].mode().iat[0], "first_seen": first[model].date().isoformat(), "n": int(len(g)),
            "median_birr": _r(g["price_birr"].median(), -3), "p25": _r(g["price_birr"].quantile(0.25), -3),
            "p75": _r(g["price_birr"].quantile(0.75), -3), "new_share": _r((g["condition"] == "new").mean() * 100),
            "monthly": [{"month": m, "n": int(r["size"]), "median_birr": _r(r["median"], -3)} for m, r in mo.iterrows()],
        })
    new_arrivals.sort(key=lambda m: -m["n"])
    mix = c.groupby([c["date_seen"].dt.to_period("Q").astype(str), "powertrain"]).size().unstack(fill_value=0)
    detail = recent[recent["model"] != "unknown"].assign(year_made=lambda x: x["listed_year"] - x["age"])
    detail = detail.groupby(["model", "powertrain", "year_made"])["price_birr"].agg(
        n="size", p25=lambda v: v.quantile(0.25), med="median", p75=lambda v: v.quantile(0.75)).reset_index()
    detail = detail[detail["n"] >= 3]
    allp = known.assign(year_made=lambda x: x["listed_year"] - x["age"]).groupby(["model", "powertrain", "year_made"])[
        "price_birr"].agg(n="size", p25=lambda v: v.quantile(0.25), med="median", p75=lambda v: v.quantile(0.75)).reset_index()
    allp = allp[allp["n"] >= 3]
    brand_of = known.groupby("model")["brand"].agg(lambda v: v.mode().iat[0])

    fx = d.groupby(d["date_seen"].dt.to_period("M").astype(str))["fx_rate"].first()
    fxp = d.groupby(d["date_seen"].dt.to_period("M").astype(str))["fx_parallel"].first()
    return {
        "meta": {
            "rows": int(len(d)), "cars": int(len(c)), "model_known": int(len(known)),
            "from": d["date_seen"].min().date().isoformat(), "to": d["date_seen"].max().date().isoformat(),
            "channels": int(d["url_or_note"].str.extract(r"t\.me/([^/]+)/")[0].nunique()),
            "websites": sorted(d.loc[~d["url_or_note"].str.startswith("t.me/"), "source"].dropna().unique().tolist()),
            "recent_from": recent["date_seen"].min().date().isoformat(),
            "note": "Asking prices from public online car listings in Ethiopia, not sale prices. USD uses approximate rates.",
        },
        "monthly": [{"month": m, "n": int(r.n), "birr": _r(r.birr, 1), "usd": _r(r.usd, 1), "par": _r(r.par, 1),
                     "raw_median_birr": _r(raw_med.get(m), -3), "fx": _r(fx.get(m), 2), "fx_par": _r(fxp.get(m), 1)}
                    for m, r in monthly.iterrows()],
        "quality": d.attrs.get("quality", {}),
        "models": models,
        "powertrain": by_pt,
        "powertrain_mix": [{"quarter": q, **{k: int(r.get(k, 0)) for k in ("fuel", "hybrid", "plugin", "electric")}}
                           for q, r in mix.iterrows()],
        "prices": [{"model": r.model, "brand": brand_of.get(r.model, "unknown"), "powertrain": r.powertrain,
                    "year_made": int(r.year_made), "n": int(r.n), "p25": _r(r.p25, -3), "median": _r(r.med, -3),
                    "p75": _r(r.p75, -3)} for r in detail.itertuples()],
        "prices_all": [{"model": r.model, "brand": brand_of.get(r.model, "unknown"), "powertrain": r.powertrain,
                        "year_made": int(r.year_made), "n": int(r.n), "p25": _r(r.p25, -3), "median": _r(r.med, -3),
                        "p75": _r(r.p75, -3)} for r in allp.itertuples()],
        "regions": regions,
        "segments": segments,
        "new_arrivals": new_arrivals,
        "features": features,
        "brands": brands,
        "lineup": lineup(),
        "price_model": _price_model(d),
        **news.load(),
        "brand_unknown": int((c["brand"] == "unknown").sum()),
        "condition": {k: int(v) for k, v in c["condition"].value_counts().items()},
        "age_bands": [{"band": str(b), "n": int(n)} for b, n in c["band"].value_counts(sort=False).items()],
    }


if __name__ == "__main__":
    data = build(load())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print(OUT, len(data["models"]), "models,", len(data["monthly"]), "months")
