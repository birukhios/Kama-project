"""Trim (option level) and import country for each saved car post.

The collector keeps no post text, so this reads each saved post again from Telegram by its id, pulls out
two labels and writes them to data/options.csv (ref, trim, imported_from). clean.load merges them in.
Nothing else from the post is kept. Run: python -m app.listings.options  (reruns skip refs already done).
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

CACHE = ROOT / "data" / "options.csv"

# Option levels as sellers write them, most specific first. Value = label shown on the site.
TRIMS: list[tuple[str, str]] = [
    (r"full\s*option|ፉል\s*ኦፕሽን|ፉል ኦፕሽን", "Full option"),
    (r"flagship", "Flagship"), (r"top\s*(?:of\s*the\s*)?(?:line|spec)", "Top spec"),
    (r"limited", "Limited"), (r"platinum", "Platinum"), (r"premium", "Premium"), (r"luxury|lux\b", "Luxury"),
    (r"honou?r(?:\s*edition)?", "Honor"), (r"champion(?:\s*edition)?", "Champion"), (r"adventure", "Adventure"),
    (r"exclusive", "Exclusive"), (r"comfort", "Comfort"), (r"standard|base\s*model", "Standard"),
    (r"vxr|vx-r", "VXR"), (r"\bvx\b", "VX"), (r"\bgxr\b", "GXR"), (r"\bgx\b", "GX"), (r"\btxl\b", "TXL"),
    (r"\btx\b", "TX"), (r"\bglx\b", "GLX"), (r"\bgls\b", "GLS"), (r"\bgl\b", "GL"), (r"\bxle\b", "XLE"),
    (r"\bxse\b", "XSE"), (r"\ble\b", "LE"), (r"\bse\b", "SE"), (r"\blx\b", "LX"), (r"\bex\b", "EX"),
    (r"\bsr\b", "SR"), (r"\bsr5\b", "SR5"), (r"\bzx\b", "ZX"), (r"\bvxi\b", "VXi"), (r"\bzxi\b", "ZXi"),
    (r"\blxi\b", "LXi"), (r"\bpro\s*max\b", "Pro Max"), (r"\bmax\b", "Max"), (r"\bgr\b", "GR"), (r"\bsport\b|\bsports\b", "Sport"),
    (r"\bturbo\b", "Turbo"),
]
TRIM_RE = [(re.compile(p, re.I), label) for p, label in TRIMS]
DRIVE = [(re.compile(r"\b(4wd|4x4|awd)\b", re.I), "4WD"), (re.compile(r"\b(2wd|4x2|fwd)\b", re.I), "2WD")]

# Where the car was shipped from (not where it was built; report.MAKER has that).
IMPORTED = {
    "Dubai / UAE": ["dubai", "uae", "ዱባይ", "emirates", "gcc"],
    "Japan": ["japan", "japanese", "ጃፓን"],
    "China": ["china", "chinese import", "ቻይና"],
    "Korea": ["korea", "ኮሪያ"],
    "USA / Canada": ["usa", "america", "american spec", "canada", "አሜሪካ"],
    "Europe": ["germany", "europe", "european", "belgium", "ጀርመን"],
    "Used in Ethiopia": ["used in ethiopia", "locally used", "local used", "ሀገር ውስጥ", "አገር ውስጥ", "ethiopian plate", "code 2", "code 3"],
}
IMPORT_RE = {k: re.compile("|".join(rf"(?<![a-z]){re.escape(w)}(?![a-z])" for w in ws), re.I) for k, ws in IMPORTED.items()}
SPEC = re.compile(r"standard[\s.:…-]*(europe|european|gcc|japan|japanese|american|usa)|"
                  r"(europe|european|gcc|japan|japanese|american|usa)\W{0,6}standard", re.I)
MADE_IN = re.compile(r"made\s+in\s+\w+|parts?\s+imported\s+from\s+\w+|\(pistons", re.I)  # factory or spare parts, not shipment


def parse_options(text: str, model: str = "") -> tuple[str, str]:
    """Return (trim, imported_from); empty strings when the post doesn't say."""
    low = unicodedata.normalize("NFKC", text).lower()
    for w in model.lower().split():  # "Yaris Cross", "Song Plus": parts of the model name are not trims
        low = re.sub(rf"\b{re.escape(w)}\b", " ", low)
    # "standard.. europe 🇪🇺" / "europe standard" is the spec the car was built to, not a "Standard" trim.
    low = SPEC.sub(lambda m: f" {m.group(1) or m.group(2)} spec ", low)
    trim = next((label for r, label in TRIM_RE if r.search(low)), "")
    drive = next((label for r, label in DRIVE if r.search(low)), "")
    if drive and trim:
        trim = f"{trim} {drive}"
    elif drive:
        trim = drive
    low = MADE_IN.sub(" ", low)
    imported = next((k for k, r in IMPORT_RE.items() if r.search(low)), "")
    return trim, imported


async def read_posts(refs: list[str], models: dict[str, str]) -> list[tuple[str, str, str]]:
    from telethon import TelegramClient

    by_channel: dict[str, list[int]] = defaultdict(list)
    for r in refs:
        _, ch, mid = r.split("/")
        by_channel[ch].append(int(mid))
    session = ROOT / "telegram_options.session"
    shutil.copy(ROOT / "telegram.session", session)  # its own copy, so the collector can keep running
    out = []
    try:
        async with TelegramClient(str(session), int(os.environ["TELEGRAM_API_ID"]), os.environ["TELEGRAM_API_HASH"]) as c:
            for ch, ids in by_channel.items():
                for i in range(0, len(ids), 100):
                    batch = []
                    for m in await c.get_messages(ch, ids=ids[i:i + 100]):
                        if m and m.text:
                            ref = f"t.me/{ch}/{m.id}"
                            batch.append((ref, *parse_options(m.text, models.get(ref, ""))))
                    out += batch
                    _save(batch)
                    print(f"  {ch}: {min(i + 100, len(ids))}/{len(ids)} posts read", flush=True)
    finally:
        for p in (session, session.with_suffix(".session-journal")):
            p.unlink(missing_ok=True)
    return out


def _save(rows: list[tuple[str, str, str]]) -> None:
    first = not CACHE.exists()
    with CACHE.open("a", newline="") as f:
        w = csv.writer(f)
        if first:
            w.writerow(["ref", "trim", "imported_from"])
        w.writerows(rows)


def fill(raw: pd.DataFrame) -> pd.DataFrame:
    """Add trim and imported_from columns (empty when unknown)."""
    raw = raw.copy()
    raw["trim"], raw["imported_from"] = "", ""
    if CACHE.exists():
        c = pd.read_csv(CACHE, dtype=str).fillna("").drop_duplicates("ref", keep="last").set_index("ref")
        raw["trim"] = raw["url_or_note"].map(c["trim"]).fillna("")
        raw["imported_from"] = raw["url_or_note"].map(c["imported_from"]).fillna("")
    return raw


def main() -> None:
    raw = pd.read_csv(OUT)
    cars = raw[(raw["family"] == "car") & raw["url_or_note"].str.startswith("t.me/")]
    done = set(pd.read_csv(CACHE, dtype=str)["ref"]) if CACHE.exists() else set()
    todo = cars[~cars["url_or_note"].isin(done)]
    print(f"{len(todo)} car posts to read ({len(done)} done before)", flush=True)
    asyncio.run(read_posts(list(todo["url_or_note"]), dict(zip(todo["url_or_note"], todo["model"], strict=True))))
    from .telegram import refresh_site
    refresh_site()


if __name__ == "__main__":
    main()
