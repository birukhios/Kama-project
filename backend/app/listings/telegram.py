"""Collect asking prices from PUBLIC Telegram channels listed in config/listings.yaml.

Needs your own Telegram API credentials (my.telegram.org) in .env:
    TELEGRAM_API_ID=...   TELEGRAM_API_HASH=...
First run asks for your phone login code in the terminal; the session file stays local (gitignored).
Only public channels: private groups are other people's conversations and are skipped.

    python -m app.listings.telegram --days 180     # backfill history
    python -m app.listings.telegram --watch        # stay connected: save new posts as they arrive,
                                                   # show a Mac notification, refresh web/market/data.json
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from .parse import Row, as_dict, parse_post

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "listings.yaml"
OUT = ROOT / "data" / "listings_raw.csv"
FIELDS = list(Row.__dataclass_fields__)


def write_rows(rows: list[Row], out: Path = OUT) -> int:
    """Append rows, skipping refs already saved, so reruns don't double count."""
    seen = set()
    if out.exists():
        with out.open() as f:
            seen = {r["url_or_note"] for r in csv.DictReader(f)}
    new = [r for r in rows if r.url_or_note not in seen]
    first = not out.exists()
    with out.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if first:
            w.writeheader()
        w.writerows(as_dict(r) for r in new)
    return len(new)


async def collect(days: int) -> int:
    from telethon import TelegramClient  # optional dependency: pip install telethon

    channels = yaml.safe_load(CONFIG.read_text()).get("telegram_channels", [])
    since = datetime.now(UTC) - timedelta(days=days)
    rows: list[Row] = []
    async with TelegramClient(str(ROOT / "telegram.session"), int(os.environ["TELEGRAM_API_ID"]),
                              os.environ["TELEGRAM_API_HASH"]) as client:
        for name in channels:
            entity = await client.get_entity(name)
            if not getattr(entity, "broadcast", False) or not getattr(entity, "username", None):
                print(f"skip {name}: not a public channel")
                continue
            n = 0
            async for msg in client.iter_messages(entity, offset_date=None):
                if msg.date < since:
                    break
                if msg.text and (row := parse_post(msg.text, msg.date.date().isoformat(), "telegram",
                                                   f"t.me/{entity.username}/{msg.id}")):
                    rows.append(row)
                    n += 1
            print(f"{name}: {n} priced posts, {write_rows(rows)} new rows saved", flush=True)
            rows = []
            try:  # show progress on the site after every channel
                refresh_site()
            except Exception as e:  # noqa: BLE001 - a failed rebuild must not stop the collection
                print(f"site rebuild skipped: {e}", flush=True)
    return 0


def notify(title: str, text: str) -> None:
    """Mac notification (no-op elsewhere). Text is already scrubbed of phones and handles."""
    if sys.platform == "darwin":
        q = lambda s: s.replace("\\", "").replace('"', "'")  # noqa: E731
        subprocess.run(["osascript", "-e", f'display notification "{q(text)}" with title "{q(title)}"'], check=False)


def refresh_site() -> None:
    """Rebuild web/market/data.json in a fresh process, so long-running jobs always use the current report code."""
    import sys
    subprocess.run([sys.executable, "-W", "ignore", "-m", "app.listings.report"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


async def watch(refresh_every: int = 600) -> None:
    from telethon import TelegramClient, events

    channels = yaml.safe_load(CONFIG.read_text()).get("telegram_channels", [])
    client = TelegramClient(str(ROOT / "telegram.session"), int(os.environ["TELEGRAM_API_ID"]), os.environ["TELEGRAM_API_HASH"])
    state = {"pending": 0, "last": 0.0}

    @client.on(events.NewMessage(chats=channels))
    async def on_post(ev):
        chat = await ev.get_chat()
        if not getattr(chat, "username", None) or not ev.raw_text:
            return
        row = parse_post(ev.raw_text, ev.date.date().isoformat(), "telegram", f"t.me/{chat.username}/{ev.id}")
        if not row or not write_rows([row]):
            return
        what = " ".join(x for x in (row.brand, row.model, str(row.year_made or "")) if x and x != "unknown") or row.family
        print(f"{ev.date:%Y-%m-%d %H:%M} @{chat.username}: {what}, {row.price_birr / 1e6:.2f}M birr ({row.powertrain})", flush=True)
        notify("New car listing", f"{what.title()}: {row.price_birr / 1e6:.2f}M birr on @{chat.username}")
        state["pending"] += 1
        if time.time() - state["last"] > refresh_every:
            refresh_site()
            print(f"  site data refreshed with {state['pending']} new rows", flush=True)
            state.update(pending=0, last=time.time())

    async with client:
        print(f"watching {len(channels)} channels; Ctrl-C to stop", flush=True)
        await client.run_until_disconnected()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--watch", action="store_true")
    a = ap.parse_args()
    if a.watch:
        asyncio.run(watch())
    else:
        print("new rows:", asyncio.run(collect(a.days)))
