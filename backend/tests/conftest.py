import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("RADAR_API_KEYS", "view-key:viewer,officer-key:officer,admin-key:admin")
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


H_VIEW = {"X-API-Key": "view-key"}
H_OFF = {"X-API-Key": "officer-key"}
H_ADMIN = {"X-API-Key": "admin-key"}
