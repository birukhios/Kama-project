"""Re-check the powertrain of saved posts tagged electric whose model is normally a fuel car.

Before 2026-12-16 any post saying "electric" (seats, windows) or "ባትሪ" (battery) was tagged electric, so
many Tucson and RAV4 posts were counted as EVs. This reads those posts again by id, runs the current parser
and writes data/powertrain_fix.csv (ref, powertrain). clean.load applies it. Run: python -m app.listings.retag
"""

from __future__ import annotations

import asyncio
import csv
import os
import shutil
from collections import defaultdict

import pandas as pd

from .parse import ELECTRIC_MODELS, parse_post
from .telegram import OUT, ROOT

CACHE = ROOT / "data" / "powertrain_fix.csv"
EV_FAMILIES = {"song plus", "song", "qin", "tang", "unknown"}


def suspects(raw: pd.DataFrame) -> pd.DataFrame:
    return raw[(raw["powertrain"] == "electric") & ~raw["model"].isin(ELECTRIC_MODELS | EV_FAMILIES)
               & raw["url_or_note"].str.startswith("t.me/")]


def fill(raw: pd.DataFrame) -> pd.DataFrame:
    if not CACHE.exists():
        return raw
    fix = pd.read_csv(CACHE, dtype=str).drop_duplicates("ref", keep="last").set_index("ref")["powertrain"]
    raw = raw.copy()
    raw["powertrain"] = raw["url_or_note"].map(fix).fillna(raw["powertrain"])
    return raw


async def run(refs: list[str]) -> None:
    from telethon import TelegramClient

    by_ch: dict[str, list[int]] = defaultdict(list)
    for r in refs:
        _, ch, mid = r.split("/")
        by_ch[ch].append(int(mid))
    session = ROOT / "telegram_retag.session"
    shutil.copy(ROOT / "telegram.session", session)  # own copy: the collector keeps running
    first = not CACHE.exists()
    try:
        async with TelegramClient(str(session), int(os.environ["TELEGRAM_API_ID"]), os.environ["TELEGRAM_API_HASH"]) as c:
            with CACHE.open("a", newline="") as f:
                w = csv.writer(f)
                if first:
                    w.writerow(["ref", "powertrain"])
                for ch, ids in by_ch.items():
                    for i in range(0, len(ids), 100):
                        for m in await c.get_messages(ch, ids=ids[i:i + 100]):
                            if m and m.text and (row := parse_post(m.text, m.date.date().isoformat(), "telegram", f"t.me/{ch}/{m.id}")):
                                w.writerow([row.url_or_note, row.powertrain])
                        f.flush()
                        print(f"  {ch}: {min(i + 100, len(ids))}/{len(ids)}", flush=True)
    finally:
        for p in (session, session.with_suffix(".session-journal")):
            p.unlink(missing_ok=True)


def main() -> None:
    todo = suspects(pd.read_csv(OUT))
    done = set(pd.read_csv(CACHE, dtype=str)["ref"]) if CACHE.exists() else set()
    refs = [r for r in todo["url_or_note"] if r not in done]
    print(f"{len(refs)} posts to re-check", flush=True)
    asyncio.run(run(refs))
    from .telegram import refresh_site
    refresh_site()


if __name__ == "__main__":
    main()
