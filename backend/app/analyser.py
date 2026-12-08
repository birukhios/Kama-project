"""Compare two uploaded images of the same view (for example Google Earth screenshots).

K-means clustering (scikit-learn) groups pixels from both images into land-cover types.
Changes between vegetation and bare ground are treated as seasonal and not counted.
This is a quick screen for officers; the Sentinel-2 pipeline is the system of record.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image
from sklearn.cluster import KMeans

TYPES = ("veg", "built", "soil", "dark")
LABELS = {"veg": "Vegetation", "built": "Roofs and concrete", "soil": "Bare soil and material", "dark": "Roads, shadow, water"}
MAX_PIXELS = 4096 * 4096


def _features(img: Image.Image, size: tuple[int, int]) -> np.ndarray:
    a = np.asarray(img.convert("RGB").resize(size, Image.Resampling.BILINEAR), dtype="float32") / 255
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    exg = np.clip(2 * g - r - b, -1, 1)
    gray = a.mean(axis=2)
    gy, gx = np.gradient(gray)
    edge = np.clip(np.hypot(gx, gy) * 4, 0, 1)
    return np.stack([r, g, b, exg * 1.2, edge * 0.9], axis=-1).reshape(-1, 5)


def _name(c: np.ndarray) -> str:
    r, g, b, exg = c[0], c[1], c[2], c[3] / 1.2
    br, sat = (r + g + b) / 3, max(r, g, b) - min(r, g, b)
    if exg > 0.04 and g >= r:
        return "veg"
    if br < 0.3:
        return "dark"
    if br > 0.58 and sat < 0.14:
        return "built"
    return "soil"


def open_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    if img.width * img.height > MAX_PIXELS:
        raise ValueError("Image too large")
    return img


def compare(before: bytes, after: bytes, width: int = 320, k: int = 5, seed: int = 7) -> dict:
    ib, ia = open_image(before), open_image(after)
    size = (width, max(80, round(width * ia.height / ia.width)))
    fb, fa = _features(ib, size), _features(ia, size)
    km = KMeans(n_clusters=k, n_init=4, random_state=seed).fit(np.vstack([fb, fa]))
    names = np.array([_name(c) for c in km.cluster_centers_])
    n = fb.shape[0]
    tb, ta = names[km.labels_[:n]], names[km.labels_[n:]]
    colour = np.linalg.norm(fa[:, :3] - fb[:, :3], axis=1)
    seasonal = ((tb == "veg") & (ta == "soil")) | ((tb == "soil") & (ta == "veg"))
    structural = (tb != ta) & (colour > 0.18) & ~seasonal
    share = lambda t, arr: float((arr == t).mean() * 100)  # noqa: E731
    change, d_built = float(structural.mean() * 100), share("built", ta) - share("built", tb)
    if change < 3:
        verdict, text = "none", "No visible change"
    elif change > 8 or abs(d_built) > 2:
        verdict, text = "progress", "Change found on the site"
    else:
        verdict, text = "unclear", "Small change: an officer should look"
    return {
        "verdict": verdict,
        "summary": text,
        "structural_change_pct": round(change, 1),
        "seasonal_change_pct": round(float((seasonal & (tb != ta)).mean() * 100), 1),
        "built_change_pts": round(d_built, 1),
        "vegetation_change_pts": round(share("veg", ta) - share("veg", tb), 1),
        "classes": {LABELS[t]: {"before_pct": round(share(t, tb), 1), "after_pct": round(share(t, ta), 1)} for t in TYPES},
        "method": "upload-kmeans",
        "caveat": "Colour clustering is a first screen; shadows, haze and misaligned screenshots also change colours.",
    }
