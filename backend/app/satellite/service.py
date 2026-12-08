"""Run a same-season, year-on-year satellite check for one project."""
from __future__ import annotations

from datetime import date, timedelta

from ..config import Settings
from .change import detect_change, ring_masks
from .stac import fetch_composite


def periods(today: date, window_days: int = 90) -> tuple[tuple[date, date], tuple[date, date]]:
    """After = the last `window_days`; before = the same window one year earlier (same season)."""
    after = (today - timedelta(days=window_days), today)
    before = (after[0] - timedelta(days=365), after[1] - timedelta(days=365))
    return before, after


def run_check(lat: float, lng: float, settings: Settings, today: date | None = None, fetch=fetch_composite) -> dict:
    before_p, after_p = periods(today or date.today())
    kw = dict(radius_m=settings.control_outer_m + 50, stac_url=settings.stac_url,
              collection=settings.s2_collection, max_cloud=settings.max_cloud)
    b = fetch(lat, lng, *before_p, **kw)
    a = fetch(lat, lng, *after_p, **kw)
    meta = {"period_before": f"{before_p[0]}/{before_p[1]}", "period_after": f"{after_p[0]}/{after_p[1]}"}
    if not b or not a:
        return {**meta, "verdict": "no-data", "reason": "No cloud-free Sentinel-2 scenes in one of the periods"}
    shape = tuple(min(x, y) for x, y in zip(a["valid"].shape, b["valid"].shape, strict=True))
    crop = lambda arr: arr[: shape[0], : shape[1]]  # noqa: E731  (grids can differ by one pixel)
    site, control = ring_masks(shape, a["pixel_m"], settings.site_radius_m, settings.control_inner_m, settings.control_outer_m)
    res = detect_change({k: crop(v) for k, v in b["bands"].items()}, {k: crop(v) for k, v in a["bands"].items()},
                        crop(b["valid"]), crop(a["valid"]), site, control)
    res.update(meta, scenes_before=b["scenes"], scenes_after=a["scenes"])
    return res
