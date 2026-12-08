"""Fetch cloud-masked Sentinel-2 L2A median composites from a public STAC catalogue.

Default catalogue: Element 84 Earth Search (free, no account). Works the same with
Microsoft Planetary Computer or Copernicus Data Space STAC by changing RADAR_STAC_URL.
"""
from __future__ import annotations

import logging
import math
from datetime import date

import numpy as np

log = logging.getLogger(__name__)

BANDS = ["blue", "green", "red", "nir", "swir16", "scl"]
# Sentinel-2 scene classification: keep vegetation(4), bare(5), water(6), unclassified(7).
VALID_SCL = (4, 5, 6, 7)


def utm_epsg(lat: float, lng: float) -> int:
    zone = int((lng + 180) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone


def bbox_around(lat: float, lng: float, radius_m: float) -> tuple[float, float, float, float]:
    dlat = radius_m / 111_320
    dlng = radius_m / (111_320 * math.cos(math.radians(lat)))
    return (lng - dlng, lat - dlat, lng + dlng, lat + dlat)


def fetch_composite(lat: float, lng: float, start: date, end: date, radius_m: float,
                    stac_url: str, collection: str, max_cloud: int) -> dict | None:
    """Return {'bands': {name: 2-D array}, 'valid': mask, 'scenes': n, 'pixel_m': 10} or None."""
    import odc.stac
    from pystac_client import Client

    bbox = bbox_around(lat, lng, radius_m)
    items = list(
        Client.open(stac_url)
        .search(collections=[collection], bbox=bbox, datetime=f"{start}/{end}",
                query={"eo:cloud_cover": {"lt": max_cloud}}, max_items=40)
        .items()
    )
    if not items:
        log.info("No Sentinel-2 scenes for %s,%s %s..%s", lat, lng, start, end)
        return None
    ds = odc.stac.load(items, bands=BANDS, bbox=bbox, crs=f"EPSG:{utm_epsg(lat, lng)}",
                       resolution=10, groupby="solar_day", chunks={})
    ds = ds.compute()
    scl = ds["scl"].values
    keep = np.isin(scl, VALID_SCL)
    out = {}
    for b in BANDS[:-1]:
        arr = ds[b].values.astype("float32")
        arr[~keep | (arr <= 0)] = np.nan
        out[b] = np.nanmedian(arr, axis=0) / 10_000.0  # reflectance
    valid = np.isfinite(out["red"]) & np.isfinite(out["nir"])
    return {"bands": out, "valid": valid, "scenes": len(items), "pixel_m": 10.0}
