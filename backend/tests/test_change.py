"""Synthetic Sentinel-2 scenes: 10 m pixels, site radius 300 m, control ring 600 to 1500 m."""
from datetime import date

import numpy as np

from app.config import Settings
from app.satellite.change import detect_change, ring_masks
from app.satellite.service import periods, run_check

N = 320  # 3.2 km square
rng = np.random.default_rng(0)


def scene(veg=0.6):
    """Grass/scrub everywhere. veg sets how green (rainy season is higher)."""
    noise = lambda: rng.normal(0, 0.005, (N, N))  # noqa: E731
    return {"blue": 0.05 + noise(), "green": 0.08 + noise(), "red": 0.10 - 0.04 * veg + noise(),
            "nir": 0.22 + 0.15 * veg + noise(), "swir16": 0.24 - 0.04 * veg + noise()}


def build(s, mask):
    """Concrete roofs: bright, SWIR above NIR."""
    for k, v in {"blue": 0.18, "green": 0.2, "red": 0.22, "nir": 0.25, "swir16": 0.32}.items():
        s[k][mask] = v
    return s


site, control = ring_masks((N, N), 10, 300, 600, 1500)
ok = np.ones((N, N), bool)


def test_greening_season_is_not_construction():
    r = detect_change(scene(0.2), scene(0.9), ok, ok, site, control)
    assert r["ndvi_site_change"] > 0.05  # the whole area greened...
    assert r["verdict"] == "none"  # ...but the site changed no more than its surroundings


def test_new_buildings_are_detected_even_in_a_season_change():
    yy, xx = np.mgrid[0:N, 0:N]
    block = (abs(yy - N / 2) < 12) & (abs(xx - N / 2) < 20)  # ~1 ha of new roofs
    r = detect_change(scene(0.3), build(scene(0.8), block), ok, ok, site, control)
    assert r["verdict"] == "progress"
    assert r["changed_fraction"] > 0.08
    assert r["built_share_after"] > r["built_share_before"]


def test_cloud_over_site_gives_no_data():
    cloudy = ok.copy()
    cloudy[site] = False
    assert detect_change(scene(), scene(), ok, cloudy, site, control)["verdict"] == "no-data"


def test_periods_compare_the_same_season():
    (b0, b1), (a0, a1) = periods(date(2026, 12, 8))
    assert (a0 - b0).days == 365 and (a1 - b1).days == 365


def test_run_check_with_injected_fetch():
    def fake(lat, lng, start, end, **kw):
        s = scene(0.3 if start.year == 2025 else 0.8)
        return {"bands": s, "valid": ok, "scenes": 4, "pixel_m": 10.0}

    r = run_check(7.0669, 38.4929, Settings(), today=date(2026, 12, 8), fetch=fake)
    assert r["verdict"] == "none" and r["scenes_after"] == 4
