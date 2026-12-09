import numpy as np
import pandas as pd

from app.valuation.model import DEFAULT_CURVES, Valuer, fit_curve, remaining_value, synthetic


def test_curve_falls_with_age_and_hours():
    c = DEFAULT_CURVES["tractor"]
    assert remaining_value(c, 0, 0) > remaining_value(c, 5, 0) > remaining_value(c, 5, 5000)


def test_curve_fit_recovers_parameters():
    df = synthetic(3000)
    g = df[df.family == "excavator"].copy()
    g["price_usd"] = g["new_price_usd"] * remaining_value(DEFAULT_CURVES["excavator"], g["age"], g["hours"])
    a, b, c = fit_curve(g, (0.8, 0.05, 0.001))
    assert abs(a - 0.92) < 0.03 and abs(b - 0.10) < 0.02


def test_model_beats_curve_and_ranges_hold_coverage():
    v = Valuer(confidence=0.9)
    rep = v.fit(synthetic(3000))
    assert rep["median_abs_error_pct"] < rep["curve_only_error_pct"]  # learned brand/condition/source effects
    assert 0.85 <= rep["coverage"] <= 0.96  # conformal guarantee holds on unseen data


def test_value_range_and_order():
    v = Valuer()
    v.fit(synthetic(2000))
    r = v.value({"family": "tractor", "age": 3, "hours": 1800, "new_price_usd": 38000, "origin": "eu_jp",
                 "condition": "good", "region": "oromia", "source": "auction"})
    assert r["low"] < r["likely"] < r["high"] < 38000


def test_schedule_shows_birr_value_rising_when_birr_falls():
    v = Valuer()
    m = {"family": "tractor", "age": 0, "hours": 0, "hours_per_year": 600, "new_price_usd": 38000}
    flat = v.schedule(m, loan_birr=38000 * 155 * 0.8, annual_rate=0.15, years=5, fx0=155)
    fall = v.schedule(m, loan_birr=38000 * 155 * 0.8, annual_rate=0.15, years=5, fx0=155, birr_fall_per_year=0.2)
    assert fall["months"][-1]["likely_birr"] > flat["months"][-1]["likely_birr"]
    assert fall["lowest_cover"] >= flat["lowest_cover"]
    assert flat["months"][-1]["balance_birr"] < 1


def test_shock_can_create_collateral_gap():
    v = Valuer()
    m = {"family": "excavator", "age": 0, "hours": 0, "hours_per_year": 2500, "new_price_usd": 110000}
    r = v.schedule(m, loan_birr=110000 * 155, annual_rate=0.15, years=5, fx0=155, market_shock=-0.4)
    assert r["extra_collateral_birr"] > 0 and r["lowest_cover"] < 1


def test_template_loader(tmp_path):
    from app.valuation.model import load_ethiopia_prices
    p = tmp_path / "p.csv"
    pd.DataFrame([{"family": "tractor", "brand": "MF", "model": "385", "year_made": 2020, "date_seen": "2026-12-01", "hours": 3000,
                   "origin": "eu_jp", "condition": "average", "region": "addis", "source": "listing", "price_birr": 3_100_000,
                   "fx_rate": 155, "new_price_usd": 38000, "url_or_note": "x"}]).to_csv(p, index=False)
    d = load_ethiopia_prices(p)
    assert d.loc[0, "age"] == 6 and np.isclose(d.loc[0, "price_usd"], 20000)
