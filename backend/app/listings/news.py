"""Events timeline and latest economic headlines for the market site.

Events are hand-curated with sources (config/market_events.yaml). Headlines come from the RSS feeds listed
there: only the title, date, link and source name are kept, and only when the title mentions a keyword.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config" / "market_events.yaml"


def events(cfg: dict) -> list[dict]:
    return sorted(({k: e.get(k) for k in ("date", "kind", "title", "effect", "source", "confidence")} for e in cfg["events"]),
                  key=lambda e: e["date"])


def headlines(cfg: dict, limit: int = 30, timeout: float = 15) -> list[dict]:
    words = re.compile(r"\b(" + "|".join(re.escape(w) for w in cfg["news_keywords"]) + r")\b", re.I)
    out = []
    for feed in cfg.get("news_feeds", []):
        try:
            r = httpx.get(feed["url"], timeout=timeout, follow_redirects=True, headers={"User-Agent": "mekina-market/1.0"})
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except (httpx.HTTPError, ET.ParseError) as e:
            print(f"news: {feed['name']} skipped ({e.__class__.__name__})")
            continue
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            if not title or not words.search(title):
                continue
            try:
                date = parsedate_to_datetime(item.findtext("pubDate") or "").date().isoformat()
            except (TypeError, ValueError):
                date = None
            out.append({"date": date, "title": title, "link": (item.findtext("link") or "").strip(), "source": feed["name"]})
    out.sort(key=lambda h: h["date"] or "", reverse=True)
    return out[:limit]


def load(fetch: bool = True) -> dict:
    cfg = yaml.safe_load(CONFIG.read_text())
    return {"events": events(cfg), "news": headlines(cfg) if fetch else []}
