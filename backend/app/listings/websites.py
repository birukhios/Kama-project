"""Car listings from two Ethiopian listing websites, written into the same raw file as the Telegram posts.

- mekina.net: its own public search API (/api/cars/search), current listings only, with publication dates.
- cargebeya.com: each ad page's schema.org "Car" data (name, price). Pages carry no date, so the date is the
  Last-Modified time of the ad's first photo on the site's storage (only the header is read, no photo is saved).

Checked 2026-12-16: neither robots.txt disallows crawling; neither terms page mentions bots or scraping.
CarGebeya's terms restrict copying or mirroring its materials, so only a few fields per ad are kept here and the
site publishes aggregates only, never listings. Seller names, phone numbers, photos and ad text are never stored.
One request per second, generic research user agent.

    python -m app.listings.websites mekina
    python -m app.listings.websites cargebeya --from-id 4500
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from .parse import parse_post
from .telegram import OUT, write_rows

UA = {"User-Agent": "Mozilla/5.0 (compatible; MekinaMarketResearch/1.0)"}
PAUSE = 1.0
LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
SPEC = re.compile(r'<span[^>]*title="(Mileage|Year|Fuel Type|Condition|Transmission|Body Type)">[^<]*</span><span title="([^"]*)"')


def _text(title: str, price: float, **spec) -> str:
    """A short post-like text the Telegram parser already understands (same brand/model/powertrain rules)."""
    bits = [title, f"price {int(price)} birr"] + [f"{k}: {v}" for k, v in spec.items() if v]
    return "\n".join(bits)


def dedupe(rows: list, days: int = 14) -> list:
    """Drop web rows that repeat a post already saved from another source (same model, year and price, within
    two weeks): Mekina posts on its Telegram channel too, so many cars appear in both."""
    if not OUT.exists():
        return rows
    seen: dict[tuple, list[datetime]] = {}
    with OUT.open() as f:
        for r in csv.DictReader(f):
            if r["family"] == "car" and r["model"] != "unknown":
                seen.setdefault((r["model"], r["year_made"], r["price_birr"]), []).append(datetime.fromisoformat(r["date_seen"]))
    out = []
    for r in rows:
        d = datetime.fromisoformat(r.date_seen)
        if not any(abs((d - x).days) <= days for x in seen.get((r.model, str(r.year_made), str(r.price_birr)), [])):
            out.append(r)
    return out


def mekina(client: httpx.Client) -> list:
    rows, page, pages = [], 1, 1
    while page <= pages:
        j = client.get("https://www.mekina.net/api/cars/search", params={"page": page}).json()
        pages = j["pagination"]["pageCount"]
        for v in j["vehicles"]:
            a = v["car"]["attributes"]
            ch, pr = a.get("car_ch") or {}, a.get("price") or {}
            if pr.get("currency", "ETB") != "ETB" or not pr.get("price"):
                continue
            name = lambda k, ch=ch: (((ch.get(k) or {}).get("data") or {}).get("attributes") or {}).get("name", "")  # noqa: E731
            title = f"{ch.get('year_made', '')} {name('brand')} {name('model')} {a.get('title', '')}"
            day = (a.get("car_publication_date") or a["createdAt"])[:10]
            r = parse_post(_text(title, pr["price"], fuel=ch.get("fuel"), mileage=ch.get("mileage")), day, "mekina.net",
                           f"mekina.net/{a.get('displayId')}")
            if r and r.family == "car":
                rows.append(r)
        print(f"  mekina.net page {page}/{pages}: {len(rows)} cars so far", flush=True)
        page += 1
        time.sleep(PAUSE)
    return rows


def _photo_date(client: httpx.Client, html: str) -> str | None:
    m = re.search(r'https://cargebeya\.s3\.amazonaws\.com/uploads/picture/url/\d+/[^"\s]+', html)
    if not m:
        return None
    h = client.head(m.group(0))
    lm = h.headers.get("last-modified")
    return parsedate_to_datetime(lm).astimezone(UTC).date().isoformat() if h.status_code == 200 and lm else None


def cargebeya(client: httpx.Client, start: int, stop: int | None, misses: int = 300) -> list:
    """Walk ad numbers upward; stop after `misses` missing ads in a row (the end of the range)."""
    rows, i, gap = [], start, 0
    while (stop is None or i <= stop) and gap < misses:
        r = client.get(f"https://www.cargebeya.com/en/ads/{i}")
        time.sleep(PAUSE)
        if r.status_code != 200:
            gap += 1
            i += 1
            continue
        gap = 0
        cars = [j for j in (json.loads(x) for x in LD.findall(r.text) if '"Car"' in x) if j.get("@type") == "Car"]
        offer = (cars[0].get("offers") or {}) if cars else {}
        if cars and offer.get("price") and offer.get("priceCurrency", "ETB") == "ETB":
            spec = dict(SPEC.findall(r.text))
            day = _photo_date(client, r.text)
            time.sleep(PAUSE)
            if day:
                row = parse_post(_text(cars[0]["name"], offer["price"], fuel=spec.get("Fuel Type"),
                                       condition=spec.get("Condition"), mileage=spec.get("Mileage")), day, "cargebeya.com",
                                 f"cargebeya.com/{i}")
                if row and row.family == "car":
                    rows.append(row)
        if i % 100 == 0:
            print(f"  cargebeya ad {i}: {len(rows)} cars so far", flush=True)
            n = write_rows(dedupe(rows))  # save as we go so a stop loses little
            rows = []
            print(f"    saved {n} new rows", flush=True)
        i += 1
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site", choices=["mekina", "cargebeya"])
    ap.add_argument("--from-id", type=int, default=4500)
    ap.add_argument("--to-id", type=int)
    a = ap.parse_args()
    with httpx.Client(headers=UA, timeout=30, follow_redirects=True) as c:
        rows = mekina(c) if a.site == "mekina" else cargebeya(c, a.from_id, a.to_id)
    kept = dedupe(rows)
    print(f"{a.site}: {len(rows)} car rows, {len(rows) - len(kept)} already seen on Telegram, saved {write_rows(kept)} new")
    from .telegram import refresh_site
    refresh_site()


if __name__ == "__main__":
    main()
