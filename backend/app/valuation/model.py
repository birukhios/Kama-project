"""Mekina Value: machine valuation for lease finance (DBE challenge 3).

Two layers, so the value is defensible even when local data is thin:
1. A depreciation curve per machine family, remaining value = (a - b*sqrt(age) - c*sqrt(hours))^2,
   fitted on price data (falls back to research defaults).
2. A LightGBM model that learns the ratio between real prices and the curve (brand, origin,
   condition, region, source), with MAPIE conformal intervals: "the real price falls in this
   range 90% of the time" on held-out data.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

# listed_year lets the model learn shifts like the July 2024 birr float; brand/model separate a Vitz from a Land Cruiser.
FEATURES = ["age", "hours", "family", "brand", "model", "powertrain", "listed_year", "origin", "condition", "region", "source"]
CATEGORICAL = ["family", "brand", "model", "powertrain", "origin", "condition", "region", "source"]
# Research-style starting points; replaced by fitted values when data exists.
DEFAULT_CURVES = {
    "tractor": (0.94, 0.105, 0.0016), "excavator": (0.92, 0.10, 0.0014), "backhoe": (0.93, 0.11, 0.0015),
    "generator": (0.90, 0.09, 0.0018), "mill": (0.88, 0.12, 0.0010), "truck": (0.93, 0.12, 0.0012),
    "loader": (0.93, 0.10, 0.0014), "grader": (0.93, 0.10, 0.0013),
    "car": (0.95, 0.10, 0.0010),  # car hours = km / 40, see app/listings/parse.py
}


def remaining_value(abc: tuple[float, float, float], age, hours):
    a, b, c = abc
    v = a - b * np.sqrt(np.maximum(age, 0)) - c * np.sqrt(np.maximum(hours, 0))
    return np.maximum(v, 0.05) ** 2


def fit_curve(df: pd.DataFrame, start: tuple[float, float, float]) -> tuple[float, float, float]:
    ratio = (df["price_usd"] / df["new_price_usd"]).clip(0.02, 1.5).to_numpy()

    def resid(p):
        return remaining_value(tuple(p), df["age"].to_numpy(), df["hours"].to_numpy()) - ratio

    r = least_squares(resid, x0=np.array(start), bounds=([0.3, 0, 0], [1.2, 0.5, 0.02]), loss="soft_l1")
    return tuple(float(x) for x in r.x)


@dataclass
class Valuer:
    confidence: float = 0.9
    curves: dict = field(default_factory=lambda: dict(DEFAULT_CURVES))
    model: object = None
    n_train: int = 0

    def _prep(self, df: pd.DataFrame) -> pd.DataFrame:
        x = df.reindex(columns=FEATURES).copy()
        for c in CATEGORICAL:
            x[c] = x[c].fillna("unknown").astype("category")
        return x

    def _curve(self, df: pd.DataFrame) -> np.ndarray:
        return np.array([remaining_value(self.curves.get(f, DEFAULT_CURVES["tractor"]), a, h)
                         for f, a, h in zip(df["family"], df["age"], df["hours"], strict=True)])

    def fit(self, df: pd.DataFrame, seed: int = 0) -> dict:
        """df needs: family, age, hours, new_price_usd, price_usd; optional origin, condition, region, source."""
        from lightgbm import LGBMRegressor
        from mapie.regression import SplitConformalRegressor

        df = df.dropna(subset=["family", "age", "hours", "new_price_usd", "price_usd"]).reset_index(drop=True)
        for fam, g in df.groupby("family"):
            if len(g) >= 30:
                self.curves[fam] = fit_curve(g, self.curves.get(fam, DEFAULT_CURVES["tractor"]))
        y = np.log(df["price_usd"] / (df["new_price_usd"] * self._curve(df)))
        x = self._prep(df)
        rng = np.random.default_rng(seed)
        idx = rng.permutation(len(df))
        n_tr, n_cal = int(len(df) * 0.6), int(len(df) * 0.2)
        tr, cal, te = idx[:n_tr], idx[n_tr:n_tr + n_cal], idx[n_tr + n_cal:]
        est = LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=15, min_child_samples=10, verbose=-1, random_state=seed)
        m = SplitConformalRegressor(estimator=est, confidence_level=self.confidence, prefit=False)
        m.fit(x.iloc[tr], y.iloc[tr])
        m.conformalize(x.iloc[cal], y.iloc[cal])
        self.model, self.n_train = m, len(tr)
        # Honest evaluation on data the model never saw.
        pred, iv = m.predict_interval(x.iloc[te])
        yt = y.iloc[te].to_numpy()
        price_err = np.abs(np.exp(pred - yt) - 1)
        curve_err = np.abs(np.exp(-yt) - 1)  # curve alone predicts ratio 1
        return {
            "rows": len(df), "test_rows": len(te),
            "coverage": round(float(((yt >= iv[:, 0, 0]) & (yt <= iv[:, 1, 0])).mean()), 3),
            "median_abs_error_pct": round(float(np.median(price_err) * 100), 1),
            "curve_only_error_pct": round(float(np.median(curve_err) * 100), 1),
            "curves": {k: [round(v, 4) for v in c] for k, c in self.curves.items()},
        }

    def value(self, machine: dict) -> dict:
        """Value today with a range. machine: family, age, hours, new_price_usd (+ optional categories)."""
        df = pd.DataFrame([machine])
        base = float(machine["new_price_usd"] * self._curve(df)[0])
        if self.model is None:
            return {"likely": base, "low": base * 0.8, "high": base * 1.2, "method": "curve-only"}
        pred, iv = self.model.predict_interval(self._prep(df))
        return {"likely": base * float(np.exp(pred[0])), "low": base * float(np.exp(iv[0, 0, 0])),
                "high": base * float(np.exp(iv[0, 1, 0])), "method": f"curve+lightgbm, {int(self.confidence * 100)}% conformal"}

    def schedule(self, machine: dict, loan_birr: float, annual_rate: float, years: int, fx0: float,
                 birr_fall_per_year: float = 0.0, market_shock: float = 0.0) -> dict:
        """Month-by-month value (USD and birr) against the loan balance."""
        age0, hpy = machine["age"], machine["hours"] / max(machine["age"], 1) if machine["age"] else machine.get("hours_per_year", 0)
        hpy = machine.get("hours_per_year", hpy)
        today = self.value(machine)
        n, r = years * 12, annual_rate / 12
        pay = loan_birr * r / (1 - (1 + r) ** -n) if r else loan_birr / n
        rv0 = remaining_value(self.curves.get(machine["family"], DEFAULT_CURVES["tractor"]), age0, hpy * age0)
        bal, rows, gap = loan_birr, [], 0.0
        for m in range(n + 1):
            age = age0 + m / 12
            k = remaining_value(self.curves.get(machine["family"], DEFAULT_CURVES["tractor"]), age, hpy * age) / rv0 * (1 + market_shock)
            fx = fx0 * (1 + birr_fall_per_year) ** (m / 12)
            row = {"month": m, "balance_birr": bal, "fx": fx,
                   **{f"{q}_usd": today[q] * k for q in ("low", "likely", "high")}}
            row.update({f"{q}_birr": row[f"{q}_usd"] * fx for q in ("low", "likely", "high")})
            gap = max(gap, bal - row["low_birr"])
            rows.append(row)
            bal = max(0.0, bal * (1 + r) - pay)
        cover = min(r_["low_birr"] / r_["balance_birr"] for r_ in rows if r_["balance_birr"] > 1)
        return {"today": today, "months": rows, "extra_collateral_birr": max(0.0, gap), "lowest_cover": cover}


def load_bluebook(path: str) -> pd.DataFrame:
    """Adapter for Kaggle 'Blue Book for Bulldozers' Train.csv (download it yourself; Kaggle terms apply).

    It has no new price, so each model's newest-year median sale price stands in for it.
    """
    raw = pd.read_csv(path, low_memory=False, parse_dates=["saledate"])
    raw = raw[(raw["YearMade"] > 1950) & raw["SalePrice"].notna()]
    df = pd.DataFrame({
        "family": raw["ProductGroup"].map({"TEX": "excavator", "BL": "backhoe", "TTT": "tractor", "WL": "loader",
                                           "SSL": "loader", "MG": "grader"}).fillna("other"),
        "age": (raw["saledate"].dt.year - raw["YearMade"]).clip(0, 40),
        "hours": raw["MachineHoursCurrentMeter"].fillna(0),
        "origin": "unknown", "condition": raw.get("UsageBand", pd.Series("unknown", index=raw.index)).fillna("unknown"),
        "region": raw["state"].fillna("unknown"), "source": "auction", "price_usd": raw["SalePrice"], "model": raw["fiBaseModel"],
    })
    newest = df[df["age"] <= 1].groupby("model")["price_usd"].median()
    df["new_price_usd"] = df["model"].map(newest)
    return df.dropna(subset=["new_price_usd"]).drop(columns="model")


PRICE_TEMPLATE_COLUMNS = ["family", "brand", "model", "year_made", "date_seen", "hours", "origin", "condition",
                          "region", "source", "price_birr", "fx_rate", "new_price_usd", "url_or_note"]


def load_ethiopia_prices(path: str) -> pd.DataFrame:
    """Hand-collected Ethiopian prices (see data/ethiopia_prices_template.csv)."""
    raw = pd.read_csv(path, parse_dates=["date_seen"])
    out = raw.assign(age=(raw["date_seen"].dt.year - raw["year_made"]).clip(0, 40), price_usd=raw["price_birr"] / raw["fx_rate"])
    return out[["family", "age", "hours", "origin", "condition", "region", "source", "price_usd", "new_price_usd"]]


def synthetic(n: int = 2000, seed: int = 1) -> pd.DataFrame:
    """Generated market for tests and demos. Not real prices."""
    rng = np.random.default_rng(seed)
    fam = rng.choice(["tractor", "excavator", "backhoe", "generator", "mill", "truck"], n)
    age = rng.integers(0, 15, n)
    hours = age * rng.uniform(300, 2500, n)
    origin = rng.choice(["eu_jp", "cn_in"], n, p=[0.4, 0.6])
    cond = rng.choice(["good", "average", "poor"], n, p=[0.3, 0.5, 0.2])
    source = rng.choice(["listing", "auction", "repossession"], n, p=[0.5, 0.3, 0.2])
    new = np.array([{"tractor": 38e3, "excavator": 110e3, "backhoe": 75e3, "generator": 28e3, "mill": 45e3, "truck": 62e3}[f] for f in fam])
    curve = np.array([remaining_value(DEFAULT_CURVES[f], a, h) for f, a, h in zip(fam, age, hours, strict=True)])
    mult = (np.where(origin == "cn_in", 0.85, 1.0) * pd.Series(cond).map({"good": 1.08, "average": 1.0, "poor": 0.85}).to_numpy()
            * pd.Series(source).map({"listing": 1.08, "auction": 0.95, "repossession": 0.85}).to_numpy())
    price = new * curve * mult * np.exp(rng.normal(0, 0.08, n))
    return pd.DataFrame({"family": fam, "age": age, "hours": hours, "origin": origin, "condition": cond,
                         "region": rng.choice(["addis", "oromia", "amhara", "sidama"], n), "source": source,
                         "new_price_usd": new, "price_usd": price})
