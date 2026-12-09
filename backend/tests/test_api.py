from pathlib import Path

from conftest import H_ADMIN, H_OFF, H_VIEW

WEB = Path(__file__).resolve().parents[2] / "web"


def test_requires_sign_in(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/health").status_code == 200


def test_lists_seeded_projects(client):
    rows = client.get("/api/projects", headers=H_VIEW).json()
    assert len([r for r in rows if r["kind"] == "site"]) == 14
    loan = next(r for r in rows if r["id"] == "kombolcha")
    assert loan["score"]["band"] == "red" and loan["is_sample"]
    site = next(r for r in rows if r["id"] == "r-kuraz1")
    assert "score" not in site and site["status"]["band"] == "red" and site["source_url"].startswith("https://")


def test_viewer_cannot_write(client):
    r = client.post("/api/projects/hawassa/verdict", json={"value": "none"}, headers=H_VIEW)
    assert r.status_code == 403


def test_officer_verdict_changes_score_and_is_audited(client):
    before = client.get("/api/projects/debrebirhan", headers=H_VIEW).json()["score"]["points"]
    r = client.post("/api/projects/debrebirhan/verdict", json={"value": "progress"}, headers=H_OFF).json()
    assert r["score"]["points"] == before - 12 and r["imagery_source"] == "Officer"
    log = client.get("/api/audit", headers=H_ADMIN).json()
    assert log[0]["action"] == "verdict.set" and log[0]["actor"].startswith("key:")
    assert client.get("/api/audit", headers=H_OFF).status_code == 403


def test_notes_and_validation(client):
    assert client.post("/api/projects/hawassa/notes", json={"text": ""}, headers=H_OFF).status_code == 422
    client.post("/api/projects/hawassa/notes", json={"text": "Second shed roofed"}, headers=H_OFF)
    d = client.get("/api/projects/hawassa", headers=H_VIEW).json()
    assert d["notes"][0]["text"] == "Second shed roofed"
    assert client.get("/api/projects/nope", headers=H_VIEW).status_code == 404


def test_satellite_check_saved(client, monkeypatch):
    import app.api as api

    monkeypatch.setattr(api, "run_check", lambda lat, lng, s: {"verdict": "none", "changed_fraction": 0.01,
                                                               "period_before": "a", "period_after": "b"})
    assert client.post("/api/projects/bolelemi/satellite-check", headers=H_OFF).json()["verdict"] == "none"
    d = client.get("/api/projects/bolelemi", headers=H_VIEW).json()
    assert d["imagery_source"] == "Satellite check" and d["score"]["points"] >= 25


def test_satellite_outage_returns_502(client, monkeypatch):
    import app.api as api

    def boom(*a):
        raise ConnectionError

    monkeypatch.setattr(api, "run_check", boom)
    assert client.post("/api/projects/bolelemi/satellite-check", headers=H_OFF).status_code == 502


def test_upload_analyser_end_to_end(client):
    files = {"before": open(WEB / "ge-2022.jpg", "rb"), "after": open(WEB / "ge-2026.jpg", "rb")}
    r = client.post("/api/projects/r-hawassa/analyse-upload", files=files, data={"apply": "true"}, headers=H_OFF)
    body = r.json()
    assert r.status_code == 200 and body["verdict"] in ("progress", "unclear", "none")
    assert body["seasonal_change_pct"] > 0
    d = client.get("/api/projects/r-hawassa", headers=H_VIEW).json()
    assert d["checks"][0]["method"] == "upload-kmeans"


def test_bad_image_rejected(client):
    files = {"before": ("a.jpg", b"not an image"), "after": ("b.jpg", b"nope")}
    assert client.post("/api/projects/hawassa/analyse-upload", files=files, headers=H_OFF).status_code == 422


def test_admin_creates_project_with_validation(client):
    body = {"id": "new-site", "kind": "site", "name": "Test", "sector": "Industrial park", "region": "Oromia",
            "lat": 8.5, "lng": 39.2, "public_status": "op"}
    assert client.post("/api/projects", json=body, headers=H_OFF).status_code == 403
    assert client.post("/api/projects", json=body, headers=H_ADMIN).status_code == 201
    assert client.post("/api/projects", json=body | {"id": "x2", "lat": 40}, headers=H_ADMIN).status_code == 422


def test_web_app_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Project Radar" in r.text and r.headers["X-Frame-Options"] == "DENY"


def test_valuation_endpoint(client):
    body = {"family": "tractor", "age": 0, "hours_per_year": 600, "new_price_usd": 38000, "loan_birr": 4_712_000,
            "annual_rate": 0.15, "years": 5, "fx_birr_per_usd": 155, "birr_fall_per_year": 0.12}
    r = client.post("/api/valuation", json=body, headers=H_VIEW).json()
    assert r["today"]["low"] < r["today"]["likely"] < r["today"]["high"]
    assert r["model"]["data"] == "synthetic sample" and r["months"][-1]["balance_birr"] < 1
