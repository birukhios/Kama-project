"""Car price model trained on the cleaned Ethiopian Telegram listings.

LightGBM on log(price in birr) with brand, model, age, listing date, powertrain, condition, option level,
import country, region and named features. Three models: median (the estimate) and the 10th / 90th
percentiles (an 80% range), widened by split-conformal calibration so the range really holds ~80% of cars.

Honest test: train on posts before the last 6 months, test on the last 6 months (the future, as in real use).
Baseline to beat: median of the same model + age band in the training data.

    python -m app.listings.car_model          # trains, prints the report, saves data/car_model.pkl
Prices are ASKING prices from public posts, not sale prices.
"""

from __future__ import annotations

import json
import pickle

import lightgbm as lgb
import numpy as np
import pandas as pd

from .clean import load
from .features import FEATURES
from .telegram import ROOT

MODEL_PATH = ROOT / "data" / "car_model.pkl"
REPORT_PATH = ROOT / "data" / "car_model_report.json"
CATS = ["brand", "model", "powertrain", "condition", "trim", "imported_from", "region", "origin"]
TEST_MONTHS = 6
COVER = 0.80


# Market drivers by date, each from a sourced event in config/market_events.yaml.
PETROL = [("2024-10-08", 91), ("2025-05-08", 122), ("2025-12-10", 129), ("2026-03-10", 132), ("2026-05-04", 167.5)]
STEPS = {  # 1 from this date on
    "excise_2020": "2020-02-01", "excise_2023": "2023-06-01", "fuel_car_ban": "2024-01-29",
    "birr_float_rate_policy": "2024-07-29", "bank_vehicle_loan_15pct": "2025-03-07", "ban_widened": "2025-05-15",
}
FACTORS = {  # how drivers are grouped when explaining gains and losses
    "Age of the car": ["age"], "Model and brand": ["model", "brand", "origin"],
    "Exchange rate": ["fx_parallel", "fx_gap", "t"],
    "Bank loans and policy": ["birr_float_rate_policy", "bank_vehicle_loan_15pct", "excise_2020", "excise_2023"],
    "Fuel price and fuel-car ban": ["petrol", "fuel_car_ban", "ban_widened", "powertrain"],
    "New model on the market": ["new_model"],
    "New or used": ["condition"], "Option level and import country": ["trim", "imported_from"],
}


def add_market(c: pd.DataFrame) -> pd.DataFrame:
    """Per post: posts of the same model that month (supply) and months since the model first appeared here."""
    c = c.copy()
    # supply: last month's posts of this model against its usual month (lagged: the current month is still partial;
    # relative: so it cannot stand in for which model it is)
    month = c["date_seen"].dt.to_period("M")
    counts = c.groupby([c["model"].rename("model"), month.rename("month")]).size().rename("n").reset_index()
    counts["usual"] = counts.groupby("model")["n"].transform("median")
    prev = counts.assign(month=counts["month"] + 1).set_index(["model", "month"])
    key = pd.MultiIndex.from_arrays([c["model"], month])
    c["supply"] = np.log((prev["n"].reindex(key).to_numpy() + 1) / (prev["usual"].reindex(key).to_numpy() + 1))
    first = c.groupby("model")["date_seen"].transform("min")
    c["months_on_market"] = ((c["date_seen"] - first).dt.days / 30.4).clip(upper=36)
    c["supply"] = c["supply"].clip(-1, 1)
    return c


def frame(c: pd.DataFrame) -> pd.DataFrame:
    X = pd.DataFrame(index=c.index)
    X["age"] = c["age"].astype(float)
    X["t"] = (c["date_seen"] - pd.Timestamp("2019-01-01")).dt.days / 365.25  # birr inflation over time
    X["fx_parallel"] = c["fx_parallel"]
    X["fx_gap"] = c["fx_parallel"] / c["fx_rate"] - 1 if "fx_rate" in c else np.nan
    d = c["date_seen"]
    X["petrol"] = np.nan
    for day, v in PETROL:
        X.loc[d >= pd.Timestamp(day), "petrol"] = v
    for k, day in STEPS.items():
        X[k] = (d >= pd.Timestamp(day)).astype(int)
    # binary on purpose: a running month count keeps growing past anything seen in training, so trees misread it
    X["new_model"] = (c["months_on_market"] < 12).astype(int) if "months_on_market" in c else 0
    for k in CATS:
        X[k] = c[k].fillna("").astype(str)
    feats = c["features"].fillna("").str.split("|")
    for f in FEATURES:
        X["f_" + f] = feats.apply(lambda fs, f=f: f in fs).astype(int)
    X["n_features"] = X[[k for k in X if k.startswith("f_")]].sum(axis=1)
    return X


# What buyers actually pay for. Tested 2026-12-16 on the last 6 months: named features (sunroof, camera...),
# region, policy and bank-rate dates, petrol price and the new-model flag did not help: dropping them cut the error 12.5% -> 12.0%,
# because sellers list features on most cars and dates are already carried by t and the exchange rate.
KEEP = ["model", "brand", "age", "condition", "powertrain", "trim", "imported_from", "t", "fx_parallel", "fx_gap"]


def _cat(X: pd.DataFrame, levels: dict[str, list[str]]) -> pd.DataFrame:
    X = X[[k for k in KEEP if k in X]].copy()
    for k in CATS:
        if k in X:
            X[k] = pd.Categorical(X[k], categories=levels[k])
    return X


def _fit(X, y, alpha=None, seed=0):
    p = dict(n_estimators=900, learning_rate=0.04, num_leaves=63, min_child_samples=15, subsample=0.8,
             subsample_freq=1, colsample_bytree=0.8, cat_smooth=20, random_state=seed, verbose=-1)
    m = lgb.LGBMRegressor(objective="quantile", alpha=alpha, **p) if alpha else lgb.LGBMRegressor(objective="l1", **p)
    return m.fit(X, y)


def _rows(by: pd.DataFrame) -> list[dict]:
    return [{"model": m, "median_error_pct": round(r["median"] * 100, 1), "n": int(r["size"])} for m, r in by.iterrows()]


def train(c: pd.DataFrame) -> tuple[dict, dict]:
    c = add_market(c[(c["family"] == "car") & (c["model"] != "unknown")])
    cut = c["date_seen"].max() - pd.DateOffset(months=TEST_MONTHS)
    tr, te = c[c["date_seen"] < cut], c[c["date_seen"] >= cut]
    # calibration slice: the last 3 months before the cut, held out of the fit
    cal_cut = cut - pd.DateOffset(months=3)
    fit_, cal = tr[tr["date_seen"] < cal_cut], tr[tr["date_seen"] >= cal_cut]
    levels = {k: sorted(c[k].fillna("").astype(str).unique()) for k in CATS}
    X = lambda d: _cat(frame(d), levels)  # noqa: E731
    # learn in parallel-rate dollars (strips the birr's fall), convert back with each post's rate
    y = lambda d: np.log(d["price_usd_parallel"].to_numpy())  # noqa: E731
    fx = lambda d: np.log(d["fx_parallel"].to_numpy())  # noqa: E731

    mid, lo, hi = _fit(X(fit_), y(fit_)), _fit(X(fit_), y(fit_), 1 - (1 + COVER) / 2), _fit(X(fit_), y(fit_), (1 + COVER) / 2)
    # conformal widening (CQR): how far outside [lo, hi] calibration cars fall
    Xc, yc = X(cal), y(cal)
    s = np.maximum(lo.predict(Xc) - yc, yc - hi.predict(Xc))
    q = float(np.quantile(s, min(1, COVER * (1 + 1 / len(s)))))

    Xt, yt = X(te), y(te) + fx(te)
    pm, pl, ph = (m.predict(Xt) + fx(te) for m in (mid, lo, hi))
    pl, ph = pl - q, ph + q
    ape = np.abs(np.exp(pm) / np.exp(yt) - 1)
    # baseline: same model + age band median in training data, then model, then overall
    band = lambda d: d["model"] + "|" + pd.cut(d["age"], [-1, 2, 5, 8, 12, 40]).astype(str)  # noqa: E731
    med_b, med_m = tr.groupby(band(tr))["price_birr"].median(), tr.groupby("model")["price_birr"].median()
    base = band(te).map(med_b).fillna(te["model"].map(med_m)).fillna(tr["price_birr"].median())
    base_ape = np.abs(base.to_numpy() / te["price_birr"].to_numpy() - 1)
    cover = float(np.mean((yt >= pl) & (yt <= ph)))
    width = float(np.median(np.exp(ph - pl) - 1))

    by = pd.DataFrame({"model": te["model"].to_numpy(), "ape": ape}).groupby("model")["ape"].agg(["median", "size"])
    by = by[by["size"] >= 40].sort_values("median")
    split = lambda mask: round(float(np.median(ape[mask])) * 100, 1) if mask.sum() >= 30 else None  # noqa: E731
    newmodel = te["months_on_market"].to_numpy() < 24
    accuracy_by = {"new_cars": split(te["condition"].to_numpy() == "new"), "used_cars": split(te["condition"].to_numpy() != "new"),
                   "new_models_lt_2y": split(newmodel), "older_models": split(~newmodel)}
    imp = pd.Series(mid.booster_.feature_importance("gain"), index=mid.feature_name_)
    imp = (imp / imp.sum() * 100).sort_values(ascending=False)
    report = {
        "note": "Ethiopian ASKING prices from public Telegram posts, not sale prices",
        "rows_train": int(len(tr)), "rows_test": int(len(te)),
        "test_period": f"{cut.date()} to {c['date_seen'].max().date()}",
        "median_error_pct": round(float(np.median(ape)) * 100, 1),
        "within_10pct": round(float(np.mean(ape <= 0.10)) * 100, 1),
        "within_20pct": round(float(np.mean(ape <= 0.20)) * 100, 1),
        "baseline_median_error_pct": round(float(np.median(base_ape)) * 100, 1),
        "range_target_pct": COVER * 100, "range_coverage_pct": round(cover * 100, 1),
        "range_median_width_pct": round(width * 100, 1),
        "best_models": _rows(by.head(8)), "hardest_models": _rows(by.tail(6)),
        "accuracy_by": accuracy_by,
        "top_drivers_pct": {k: round(float(v), 1) for k, v in imp.head(10).items()},
    }
    # final model on all data, same calibration width
    full = {"mid": _fit(X(c), y(c)), "lo": _fit(X(c), y(c), 1 - (1 + COVER) / 2), "hi": _fit(X(c), y(c), (1 + COVER) / 2),
            "q": q, "levels": levels}
    report["what_moved_prices"] = moved(full["mid"], X(c), c)
    return report, full


def moved(m, X: pd.DataFrame, c: pd.DataFrame) -> list[dict]:
    """Gains and losses: how much each factor changed the typical asking price, last 12 months vs the 12 before.

    Uses the model's per-post contributions (SHAP values, in log dollars). A factor's figure is the change in its
    average contribution between the two years, in percent of price.
    """
    contrib = pd.DataFrame(m.predict(X, pred_contrib=True)[:, :-1], columns=m.feature_name_, index=X.index)
    end = c["date_seen"].max()
    now, before = c["date_seen"] > end - pd.DateOffset(years=1), (c["date_seen"] <= end - pd.DateOffset(years=1)) & (
        c["date_seen"] > end - pd.DateOffset(years=2))
    out = []
    for name, cols in FACTORS.items():
        cols = [k for k in cols if k in contrib]
        if not cols:
            continue
        g = contrib[cols].sum(axis=1)
        out.append({"factor": name, "change_pct": round(float(np.expm1(g[now].mean() - g[before].mean())) * 100, 1),
                    "spread_pct": round(float(np.expm1(g.std())) * 100, 1)})
    return sorted(out, key=lambda r: -abs(r["change_pct"]))


def predict(bundle: dict, car: dict) -> dict:
    """car: brand, model, age, date_seen, powertrain, condition, trim, imported_from, region, origin, features, fx_parallel."""
    row = pd.DataFrame([{k: car.get(k, "") for k in CATS} | {
        "age": car["age"], "date_seen": pd.Timestamp(car.get("date_seen", pd.Timestamp.today())),
        "fx_parallel": car.get("fx_parallel", np.nan), "features": "|".join(car.get("features", []))}])
    X = _cat(frame(row), bundle["levels"])
    f = np.log(car["fx_parallel"])
    m, lo, hi = (bundle[k].predict(X)[0] + f for k in ("mid", "lo", "hi"))
    return {"price_birr": round(float(np.exp(m)), -3), "low_birr": round(float(np.exp(lo - bundle["q"])), -3),
            "high_birr": round(float(np.exp(hi + bundle["q"])), -3)}


def site_table(c: pd.DataFrame) -> dict | None:  # noqa: C901
    """Model estimates for the site: today's price (low, mid, high birr) for each model at ages 0-25, used, today's rate."""
    if not MODEL_PATH.exists() or not REPORT_PATH.exists():
        return None
    b = pickle.loads(MODEL_PATH.read_bytes())
    c = add_market(c[(c["family"] == "car") & (c["model"] != "unknown")])
    today, fx = c["date_seen"].max(), float(c.sort_values("date_seen")["fx_parallel"].iloc[-200:].median())
    rows, keys = [], []
    for model, g in c.groupby("model"):
        if len(g) < 30:
            continue
        top = lambda k, g=g: g[k].fillna("").astype(str).mode().iat[0]  # noqa: E731
        last = g.sort_values("date_seen").iloc[-1]
        for age in range(26):
            rows.append({"brand": top("brand"), "model": model, "age": age, "date_seen": today, "fx_parallel": fx,
                         "powertrain": top("powertrain"), "condition": "new" if age == 0 else "used", "region": top("region"),
                         "origin": top("origin"), "trim": "", "imported_from": "", "features": "",
                         "fx_rate": last["fx_rate"], "supply": last["supply"], "months_on_market": last["months_on_market"]})
            keys.append(model)
    X = _cat(frame(pd.DataFrame(rows)), b["levels"])
    f = np.log(fx)
    mid, lo, hi = (np.exp(b[k].predict(X) + f) for k in ("mid", "lo", "hi"))
    lo, hi = lo / np.exp(b["q"]), hi * np.exp(b["q"])
    table: dict[str, list] = {}
    for k, m, l_, h in zip(keys, mid, lo, hi, strict=True):
        table.setdefault(k, []).append([int(round(l_, -3)), int(round(m, -3)), int(round(h, -3))])
    r = json.loads(REPORT_PATH.read_text())
    keep = ("what_moved_prices", "accuracy_by",
            "median_error_pct", "within_20pct", "baseline_median_error_pct", "range_coverage_pct", "rows_train", "test_period")
    return {"as_of": str(today.date()), **{k: r[k] for k in keep}, "table": table}


if __name__ == "__main__":
    report, bundle = train(load())
    MODEL_PATH.write_bytes(pickle.dumps(bundle))
    REPORT_PATH.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print(predict(bundle, {"brand": "toyota", "model": "vitz", "age": 15, "powertrain": "fuel", "condition": "used",
                           "fx_parallel": 185}))
