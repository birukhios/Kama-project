import json
from pathlib import Path

from app.scoring import load_rules, score_loan, site_status

DATA = json.loads((Path(__file__).resolve().parents[1] / "data/sample_portfolio.json").read_text())


def score(pid, verdict=None, src="Officer"):
    p = next(x for x in DATA if x["id"] == pid)
    return score_loan(planned_progress=p["planned_progress"], satellite_progress=p["context"]["satellite_progress"],
                      imagery_verdict=verdict, verdict_source=src, behaviour=p["behaviour"], context=p["context"], region=p["region"])


def test_matches_prototype_scores():
    # Same numbers the web prototype shows, so server and UI agree.
    assert score("kombolcha").points == 133 and score("kombolcha").band == "red"
    assert score("hawassa").points == 55
    assert score("bolelemi").band == "green"


def test_every_point_has_a_reason():
    s = score("gambella")
    assert s.points == sum(p for _, p in s.reasons)
    assert all(t for t, _ in s.reasons)
    assert s.rules_version == load_rules()["version"]


def test_officer_progress_removes_satellite_points():
    before, after = score("debrebirhan"), score("debrebirhan", "progress")
    assert before.points - after.points == 12  # 30-point gap = mid tier


def test_no_change_verdict_adds_points_and_names_source():
    s = score("bolelemi", "none", "Satellite check")
    assert ("Satellite check: no visible change on imagery", 25) in s.reasons


def test_site_status_is_not_a_credit_score():
    assert site_status("stalled", None)["band"] == "red"
    assert site_status("risk", "none")["band"] == "red"
    assert site_status("op", "none")["band"] == "green"
