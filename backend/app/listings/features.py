"""Factory features named in each saved car post: sunroof, leather seats, push start, camera...

Reads each saved post again by id (the collector keeps no text), keeps only the feature labels and writes
data/features.csv (ref, features "|"-joined). clean.load merges them; report.py prices each feature.
Run: python -m app.listings.features   (reruns skip refs already done)
"""

from __future__ import annotations

import asyncio
import csv
import os
import re
import shutil
import unicodedata
from collections import defaultdict

import pandas as pd

from .telegram import OUT, ROOT

CACHE = ROOT / "data" / "features.csv"

FEATURES: dict[str, str] = {
    "Sunroof": r"sun\s*-?roof|moon\s*-?roof|ሰን\s*ሩፍ|ሳንሩፍ",
    "Panoramic roof": r"panoram",
    "Leather seats": r"leather|ቆዳ\s*ወንበር|ሌዘር",
    "Push start / smart key": r"push\s*(?:to\s*)?start|keyless|smart\s*key|start\s*stop\s*button",
    "Reverse camera": r"(?:back|rear|reverse|reversing)\s*camera|back\s*cam\b|ካሜራ",
    "360° camera": r"360\s*(?:°|degree|deg)?\s*camera|360\s*view|\b360\b",
    "Touch screen / CarPlay": r"touch\s*screen|android\s*(?:screen|auto|player)|car\s*play|carplay|navigation|\bgps\b|big\s*screen",
    "Cruise control": r"cruise",
    "Alloy wheels": r"alloy|\brims?\b|ጆንት|ጅንት",
    "Heated / cooled seats": r"(?:heated|ventilated|cooling|cooled)\s*seats?",
    "Power seats": r"(?:power|electric|memory)\s*seats?",
    "Climate / dual A/C": r"climate|dual\s*(?:zone\s*)?a/?c|rear\s*a/?c|auto\s*a/?c",
    "Parking sensors": r"parking\s*sensor|sensors?\b",
    "LED lights": r"\bled\b|projector",
    "7 seats": r"\b7\s*-?\s*seat|seven\s*seat|third\s*row|3rd\s*row",
    "Tinted windows": r"tint",
    "Lane / safety assist": r"lane\s*(?:assist|keep|departure)|adaptive\s*cruise|blind\s*spot|\badas\b|collision",
    "New tyres": r"new\s*(?:tyres?|tires?)|አዲስ\s*ጎማ",
}
FEATURE_RE = {k: re.compile(v, re.I) for k, v in FEATURES.items()}


def parse_features(text: str) -> list[str]:
    low = unicodedata.normalize("NFKC", text).lower()
    found = [k for k, r in FEATURE_RE.items() if r.search(low)]
    if "360° camera" in found and "Reverse camera" not in found:
        found.append("Reverse camera")  # a 360 system includes the rear view
    return found


def fill(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.copy()
    raw["features"] = ""
    if CACHE.exists():
        c = pd.read_csv(CACHE, dtype=str).fillna("").drop_duplicates("ref", keep="last").set_index("ref")["features"]
        raw["features"] = raw["url_or_note"].map(c).fillna("")
    return raw


async def run(refs: list[str]) -> None:
    from telethon import TelegramClient

    by_ch: dict[str, list[int]] = defaultdict(list)
    for r in refs:
        _, ch, mid = r.split("/")
        by_ch[ch].append(int(mid))
    session = ROOT / "telegram_features.session"
    shutil.copy(ROOT / "telegram.session", session)  # own copy: the collector keeps running
    first = not CACHE.exists()
    try:
        async with TelegramClient(str(session), int(os.environ["TELEGRAM_API_ID"]), os.environ["TELEGRAM_API_HASH"]) as c:
            with CACHE.open("a", newline="") as f:
                w = csv.writer(f)
                if first:
                    w.writerow(["ref", "features"])
                for ch, ids in by_ch.items():
                    for i in range(0, len(ids), 100):
                        for m in await c.get_messages(ch, ids=ids[i:i + 100]):
                            if m and m.text:
                                w.writerow([f"t.me/{ch}/{m.id}", "|".join(parse_features(m.text))])
                        f.flush()
                        print(f"  {ch}: {min(i + 100, len(ids))}/{len(ids)}", flush=True)
    finally:
        for p in (session, session.with_suffix(".session-journal")):
            p.unlink(missing_ok=True)


def main() -> None:
    raw = pd.read_csv(OUT)
    cars = raw[(raw["family"] == "car") & raw["url_or_note"].str.startswith("t.me/")]
    done = set(pd.read_csv(CACHE, dtype=str)["ref"]) if CACHE.exists() else set()
    refs = [r for r in cars["url_or_note"] if r not in done]
    print(f"{len(refs)} car posts to read", flush=True)
    asyncio.run(run(refs))
    from .telegram import refresh_site
    refresh_site()


if __name__ == "__main__":
    main()
