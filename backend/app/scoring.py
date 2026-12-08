"""Explainable rules + points scorecard.

Every point has a plain-language reason, so an officer can check a score by hand.
Rules live in config/scoring.yaml; the version is stored with each score for audit.
"""
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from statistics import mean

import yaml

from .config import get_settings


@dataclass
class Score:
    points: int
    band: str  # red | amber | green
    reasons: list[tuple[str, int]] = field(default_factory=list)
    rules_version: str = ""

    def as_dict(self) -> dict:
        return {
            "points": self.points,
            "band": self.band,
            "reasons": [{"text": t, "points": p} for t, p in self.reasons],
            "rules_version": self.rules_version,
        }


@lru_cache
def load_rules(path: str | None = None) -> dict:
    p = Path(path or get_settings().scoring_config)
    if not p.is_absolute():
        p = Path(__file__).resolve().parent.parent / p
    return yaml.safe_load(p.read_text())


def _tiered(value: float, tiers: list[dict]) -> int:
    for t in tiers:  # tiers are ordered from highest threshold down
        if value > t["above"]:
            return t["points"]
    return 0


def score_loan(
    *,
    planned_progress: float,
    satellite_progress: float | None,
    imagery_verdict: str | None,
    verdict_source: str,
    behaviour: dict,
    context: dict,
    region: str,
    rules: dict | None = None,
) -> Score:
    r = rules or load_rules()
    reasons: list[tuple[str, int]] = []

    # Satellite. A human or automatic verdict beats the progress estimate.
    sat = r["satellite"]
    if imagery_verdict == "none":
        reasons.append((f"{verdict_source}: no visible change on imagery", sat["no_change"]))
    elif imagery_verdict != "progress" and satellite_progress is not None:
        gap = planned_progress - satellite_progress
        if gap > sat["gap_high"]["above"]:
            reasons.append((f"Satellite: {satellite_progress:.0%} built vs {planned_progress:.0%} planned", sat["gap_high"]["points"]))
        elif gap > sat["gap_mid"]["above"]:
            reasons.append((f"Satellite: progress {gap * 100:.0f} points behind plan", sat["gap_mid"]["points"]))

    # Behaviour.
    b = r["behaviour"]
    late = behaviour.get("days_late") or []
    if late:
        avg = mean(late[-3:])
        pts = _tiered(avg, b["days_late_avg_last3"])
        if pts:
            reasons.append((f"Paying {avg:.0f} days late on average", pts))
    delay = behaviour.get("report_delay_weeks", 0) or 0
    pts = _tiered(delay, b["report_delay_weeks"])
    if pts:
        reasons.append((f"Progress report {delay} weeks late", pts))
    extra = behaviour.get("extra_money_requests", 0) or 0
    if extra:
        rule = b["extra_money_request"]
        reasons.append((f"{extra} request{'s' if extra > 1 else ''} for extra money", min(rule["max"], extra * rule["each"])))
    missed = behaviour.get("missed_contacts", 0) or 0
    if missed:
        rule, pl = b["missed_contact"], "s" if missed > 1 else ""
        reasons.append((f"{missed} missed contact{pl} or visit{pl}", min(rule["max"], missed * rule["each"])))

    # Context.
    c = r["context"]
    sec = context.get("security_level", 0) or 0
    if sec:
        reasons.append((f"Security stress in {region} (level {sec})", sec * c["security_level_each"]))
    price = context.get("price_change_pct", 0) or 0
    pts = _tiered(price, c["price_change_pct"])
    if pts:
        reasons.append((f"Key prices moved {price:.0f}%", pts))
    if context.get("fx_imports"):
        reasons.append(("Imports paid in foreign currency", c["fx_imports"]))

    reasons.sort(key=lambda x: -x[1])
    total = sum(p for _, p in reasons)
    band = "red" if total >= r["bands"]["red"] else "amber" if total >= r["bands"]["amber"] else "green"
    return Score(total, band, reasons, str(r.get("version", "")))


def site_status(public_status: str, imagery_verdict: str | None) -> dict:
    """Public sites get a status, never a credit score."""
    band = {"stalled": "red", "risk": "amber"}.get(public_status, "green")
    note = ""
    if imagery_verdict == "none" and public_status != "op":
        band, note = "red", "Imagery shows no change at a site reported unfinished"
    elif imagery_verdict == "progress" and public_status != "op":
        band, note = "amber", "Imagery shows activity at a site reported unfinished"
    return {"band": band, "note": note}
