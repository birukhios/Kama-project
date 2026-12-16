"""Fill in year made (and mileage) for @mekinanet posts, which leave them out.

Each @mekinanet post links to its listing on mekina.net (www.mekina.net/telegram/<id>), whose page has a
"Year" and "Mileage" field. mekina.net's robots.txt and terms (checked Dec 2026) don't restrict reading it.
We read one page per second and keep only the year and mileage; no seller details or text are stored.
Listings that were removed show no fields and stay without a year (then clean.py drops them as before).
Results go to data/mekina_fields.csv; clean.load merges them in, so listings_raw.csv is never rewritten.

Run from backend/: python -m app.listings.mekina
"""
from __future__ import annotations

import asyncio
import csv
import html
import os
import re
import shutil
import time

import httpx
import pandas as pd

from .parse import KM_PER_HOUR
from .telegram import OUT, ROOT

CACHE = ROOT / "data" / "mekina_fields.csv"
LINK = re.compile(r"mekina\.net/telegram/(\d+)")
FIELDS = re.compile(r"Year (\d{4}) .{0,200}?Mileage ([\d,\.]+\s*km|N/A)", re.S)


def page_fields(client: httpx.Client, lid: str) -> tuple[int | None, float | None]:
    r = client.get(f"https://www.mekina.net/telegram/{lid}")
    if r.status_code != 200:
        return None, None
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S)
    text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))
    m = FIELDS.search(text)
    if not m:
        return None, None
    km = None if m.group(2) == "N/A" else float(re.sub(r"[^\d]", "", m.group(2)) or 0) or None
    return int(m.group(1)), km


async def post_links(refs: set[str]) -> dict[str, str]:
    """t.me ref -> mekina.net listing id, for the posts that lack a year."""
    from telethon import TelegramClient

    # Newest first: only posts since mekina.net's current site carry a /telegram/<id> link; older ones link to
    # listings that no longer exist, so stop after 5 batches in a row without a link.
    ids = sorted((int(r.rsplit("/", 1)[1]) for r in refs), reverse=True)
    empty, state = 0, {"last": 0}
    out: dict[str, str] = {}
    # A copy of the session, so this can run while the collector holds telegram.session open.
    session = ROOT / "telegram_mekina.session"
    shutil.copy(ROOT / "telegram.session", session)
    async with TelegramClient(str(session), int(os.environ["TELEGRAM_API_ID"]),
                              os.environ["TELEGRAM_API_HASH"]) as c:
        for i in range(0, len(ids), 100):
            for m in await c.get_messages("mekinanet", ids=ids[i:i + 100]):
                if m and m.text and (k := LINK.search(m.text)):
                    out[f"t.me/mekinanet/{m.id}"] = k.group(1)
            print(f"  posts {min(i + 100, len(ids))}/{len(ids)} read, {len(out)} links", flush=True)
            empty = empty + 1 if len(out) == state["last"] else 0
            state["last"] = len(out)
            if empty >= 5:
                print("  reached posts from before the current site; stopping", flush=True)
                break
    return out


def main() -> None:
    raw = pd.read_csv(OUT)
    todo = raw[raw["url_or_note"].str.startswith("t.me/mekinanet/") & raw["year_made"].isna()]
    done = pd.read_csv(CACHE, dtype=str) if CACHE.exists() else pd.DataFrame(columns=["ref", "year", "km"])
    seen = set(done["ref"])
    refs = set(todo["url_or_note"]) - seen
    print(f"{len(todo)} mekinanet posts without a year, {len(refs)} not looked up yet", flush=True)
    links = asyncio.run(post_links(refs))
    print(f"{len(links)} have a mekina.net link", flush=True)
    new = not CACHE.exists()
    with CACHE.open("a", newline="") as f, httpx.Client(timeout=20, follow_redirects=True,
                                                         headers={"User-Agent": "Mozilla/5.0"}) as client:
        w = csv.writer(f)
        if new:
            w.writerow(["ref", "year", "km"])
        for n, (ref, lid) in enumerate(links.items(), 1):
            try:
                year, km = page_fields(client, lid)
            except httpx.HTTPError:
                year, km = None, None
            w.writerow([ref, year or "", km or ""])
            if n % 100 == 0:
                f.flush()
                print(f"{n}/{len(links)} pages read", flush=True)
            time.sleep(1)
    from .telegram import refresh_site
    refresh_site()
    print("done; years merged and the site rebuilt", flush=True)


def fill(raw: pd.DataFrame) -> pd.DataFrame:
    """Add looked-up years and mileage to posts that lack them (used by clean.load)."""
    if not CACHE.exists():
        return raw
    cache = pd.read_csv(CACHE).dropna(subset=["year"]).drop_duplicates("ref", keep="last").set_index("ref")
    raw = raw.copy()
    year, km = raw["url_or_note"].map(cache["year"]), raw["url_or_note"].map(cache["km"])
    raw["year_made"] = raw["year_made"].fillna(year)
    raw["hours"] = raw["hours"].fillna(km / KM_PER_HOUR)
    return raw


if __name__ == "__main__":
    main()
