"""Change detection on Sentinel-2 composites, using numpy only (fully testable offline).

Method (difference-in-differences with a control ring):
1. Spectral indices per pixel: NDVI (vegetation), NDBI (built-up), BSI (bare soil / earthworks).
2. Change per pixel = after - before.
3. The ring of land around the site (control) shows what changed for reasons unrelated to the
   project: season, rainfall, haze. Its median change is subtracted from the site's change.
4. A site pixel counts as structurally changed when its adjusted NDBI or BSI change is beyond
   max(floor, 3 x MAD of the control ring). NDVI alone never counts, so greening does not
   look like construction.
5. A 3x3 majority filter removes single-pixel noise; real works cover clusters of pixels.
"""
from __future__ import annotations

import numpy as np

EPS = 1e-6
FLOOR = 0.05  # minimum index change that counts, even in a very stable control ring


def indices(b: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    blue, red, nir, swir = (b[k].astype("float64") for k in ("blue", "red", "nir", "swir16"))
    return {
        "ndvi": (nir - red) / (nir + red + EPS),
        "ndbi": (swir - nir) / (swir + nir + EPS),
        "bsi": ((swir + red) - (nir + blue)) / ((swir + red) + (nir + blue) + EPS),
    }


def ring_masks(shape: tuple[int, int], pixel_m: float, site_r: float, inner_r: float, outer_r: float,
               center: tuple[float, float] | None = None) -> tuple[np.ndarray, np.ndarray]:
    h, w = shape
    cy, cx = center if center else ((h - 1) / 2, (w - 1) / 2)
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.hypot(yy - cy, xx - cx) * pixel_m
    return dist <= site_r, (dist >= inner_r) & (dist <= outer_r)


def majority3(mask: np.ndarray) -> np.ndarray:
    """Keep a pixel only if at least 5 of its 3x3 neighbourhood changed (removes speckle noise)."""
    p = np.pad(mask.astype("uint8"), 1)
    h, w = mask.shape
    count = sum(p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3))
    return count >= 5


def _mad(x: np.ndarray) -> float:
    return float(np.median(np.abs(x - np.median(x)))) if x.size else 0.0


def detect_change(before: dict[str, np.ndarray], after: dict[str, np.ndarray],
                  valid_before: np.ndarray, valid_after: np.ndarray,
                  site: np.ndarray, control: np.ndarray) -> dict:
    ib, ia = indices(before), indices(after)
    valid = valid_before & valid_after & np.isfinite(ia["ndbi"]) & np.isfinite(ib["ndbi"])
    s, c = site & valid, control & valid
    valid_frac = float(s.sum() / max(site.sum(), 1))
    if valid_frac < 0.5 or c.sum() < 20:
        return {"verdict": "no-data", "valid_fraction": round(valid_frac, 3),
                "reason": "Too much cloud or missing data over the site or its surroundings"}

    out: dict = {"valid_fraction": round(valid_frac, 3), "site_pixels": int(s.sum()), "control_pixels": int(c.sum())}
    structural = np.zeros_like(s)
    for k in ("ndvi", "ndbi", "bsi"):
        d = ia[k] - ib[k]
        ctrl = d[c]
        base, spread = float(np.median(ctrl)), _mad(ctrl)
        adj = d - base
        out[f"{k}_site_change"] = round(float(np.median(d[s])), 4)
        out[f"{k}_control_change"] = round(base, 4)
        out[f"{k}_adjusted"] = round(float(np.median(adj[s])), 4)
        if k in ("ndbi", "bsi"):
            structural |= np.abs(adj) > max(FLOOR, 3 * spread)
    structural = majority3(structural)
    changed = float((structural & s).sum() / s.sum())
    built_b = float(((ib["ndbi"] > 0) & (ib["ndvi"] < 0.2))[s].mean())
    built_a = float(((ia["ndbi"] > 0) & (ia["ndvi"] < 0.2))[s].mean())
    out.update(changed_fraction=round(changed, 4), built_share_before=round(built_b, 4), built_share_after=round(built_a, 4))

    if changed >= 0.08 or out["ndbi_adjusted"] > 0.03 or out["bsi_adjusted"] > 0.04:
        out["verdict"] = "progress"
        out["reason"] = "The site changed more than its surroundings (new structures or earthworks)"
    elif changed < 0.03 and abs(out["ndbi_adjusted"]) < 0.01 and abs(out["bsi_adjusted"]) < 0.015:
        out["verdict"] = "none"
        out["reason"] = "The site changed no more than its surroundings"
    else:
        out["verdict"] = "unclear"
        out["reason"] = "Some change, but not enough to be sure; an officer should look"
    return out
