from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import analyser
from .auth import User, require
from .config import get_settings
from .db import get_db
from .models import AuditLog, Note, Project, SatelliteCheck, Verdict
from .satellite.service import run_check
from .scoring import load_rules, score_loan, site_status

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
MAX_UPLOAD = 15 * 1024 * 1024
VerdictValue = Literal["progress", "none", "unclear"]


# ---------- helpers ----------
def audit(db: Session, user: User, action: str, project_id: str | None, **detail) -> None:
    db.add(AuditLog(actor=user.name, action=action, project_id=project_id, detail=detail))


def imagery(p: Project) -> tuple[str | None, str]:
    """Latest officer verdict wins; otherwise the latest automatic check."""
    if p.verdicts:
        return p.verdicts[0].value, "Officer"
    for c in p.checks:
        if c.verdict in ("progress", "none", "unclear"):
            return c.verdict, "Analyser" if c.method == "upload-kmeans" else "Satellite check"
    return None, ""


def summary(p: Project) -> dict:
    v, src = imagery(p)
    base = {
        "id": p.id, "kind": p.kind, "name": p.name, "sector": p.sector, "region": p.region, "place": p.place,
        "lat": p.lat, "lng": p.lng, "location_exact": p.location_exact, "is_sample": p.is_sample,
        "imagery_verdict": v, "imagery_source": src,
        "last_check": p.checks[0].metrics | {"verdict": p.checks[0].verdict, "method": p.checks[0].method,
                                             "at": p.checks[0].created_at.isoformat()} if p.checks else None,
    }
    if p.kind == "loan":
        sc = score_loan(planned_progress=p.planned_progress or 0, satellite_progress=p.context.get("satellite_progress"),
                        imagery_verdict=v, verdict_source=src, behaviour=p.behaviour, context=p.context, region=p.region)
        base |= {"loan_m_birr": p.loan_m_birr, "disbursed_pct": p.disbursed_pct, "planned_progress": p.planned_progress,
                 "behaviour": p.behaviour, "context": p.context, "score": sc.as_dict()}
    else:
        base |= {"public_status": p.public_status, "status_text": p.status_text, "source_url": p.source_url,
                 "status": site_status(p.public_status, v)}
    return base


def get_project(db: Session, pid: str) -> Project:
    p = db.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


# ---------- schemas ----------
class ProjectIn(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{2,64}$")
    kind: Literal["loan", "site"]
    name: str = Field(max_length=200)
    sector: str = Field(max_length=100)
    region: str = Field(max_length=100)
    place: str = ""
    lat: float = Field(ge=3, le=15.5)
    lng: float = Field(ge=32.5, le=48.5)
    location_exact: bool = False
    loan_m_birr: float | None = None
    disbursed_pct: float | None = Field(default=None, ge=0, le=100)
    planned_progress: float | None = Field(default=None, ge=0, le=1)
    behaviour: dict = {}
    context: dict = {}
    public_status: Literal["", "op", "risk", "stalled"] = ""
    status_text: str = ""
    source_url: str = ""


class ProjectPatch(BaseModel):
    behaviour: dict | None = None
    context: dict | None = None
    disbursed_pct: float | None = Field(default=None, ge=0, le=100)
    planned_progress: float | None = Field(default=None, ge=0, le=1)
    lat: float | None = Field(default=None, ge=3, le=15.5)
    lng: float | None = Field(default=None, ge=32.5, le=48.5)
    location_exact: bool | None = None


class VerdictIn(BaseModel):
    value: VerdictValue


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


# ---------- routes ----------
@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/scoring-rules")
def rules(_: User = Depends(require("viewer"))) -> dict:
    return load_rules()


@router.get("/projects")
def list_projects(kind: Literal["loan", "site"] | None = None, db: Session = Depends(get_db),
                  _: User = Depends(require("viewer"))) -> list[dict]:
    q = select(Project)
    if kind:
        q = q.where(Project.kind == kind)
    return [summary(p) for p in db.scalars(q)]


@router.get("/projects/{pid}")
def project_detail(pid: str, db: Session = Depends(get_db), _: User = Depends(require("viewer"))) -> dict:
    p = get_project(db, pid)
    return summary(p) | {
        "notes": [{"text": n.text, "by": n.created_by, "at": n.created_at.isoformat()} for n in p.notes],
        "checks": [{"method": c.method, "verdict": c.verdict, "metrics": c.metrics, "at": c.created_at.isoformat(),
                    "by": c.created_by, "period_before": c.period_before, "period_after": c.period_after} for c in p.checks[:20]],
        "verdicts": [{"value": v.value, "by": v.created_by, "at": v.created_at.isoformat()} for v in p.verdicts[:20]],
    }


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(require("admin"))) -> dict:
    if db.get(Project, body.id):
        raise HTTPException(409, "Project id already exists")
    p = Project(**body.model_dump())
    db.add(p)
    audit(db, user, "project.create", p.id, name=p.name)
    db.commit()
    return summary(p)


@router.patch("/projects/{pid}")
def update_project(pid: str, body: ProjectPatch, db: Session = Depends(get_db), user: User = Depends(require("officer"))) -> dict:
    p = get_project(db, pid)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(p, k, ({**getattr(p, k), **v} if k in ("behaviour", "context") else v))
    audit(db, user, "project.update", pid, **changes)
    db.commit()
    db.refresh(p)
    return summary(p)


@router.post("/projects/{pid}/verdict")
def set_verdict(pid: str, body: VerdictIn, db: Session = Depends(get_db), user: User = Depends(require("officer"))) -> dict:
    p = get_project(db, pid)
    db.add(Verdict(project_id=pid, value=body.value, created_by=user.name))
    audit(db, user, "verdict.set", pid, value=body.value)
    db.commit()
    db.refresh(p)
    return summary(p)


@router.post("/projects/{pid}/notes", status_code=201)
def add_note(pid: str, body: NoteIn, db: Session = Depends(get_db), user: User = Depends(require("officer"))) -> dict:
    get_project(db, pid)
    n = Note(project_id=pid, text=body.text.strip(), created_by=user.name)
    db.add(n)
    audit(db, user, "note.add", pid)
    db.commit()
    return {"text": n.text, "by": n.created_by, "at": n.created_at.isoformat()}


@router.post("/projects/{pid}/satellite-check")
def satellite_check(pid: str, db: Session = Depends(get_db), user: User = Depends(require("officer"))) -> dict:
    p = get_project(db, pid)
    try:
        res = run_check(p.lat, p.lng, get_settings())
    except Exception as e:  # network or catalogue failure
        log.exception("Satellite check failed for %s", pid)
        raise HTTPException(502, f"Satellite service unavailable: {e.__class__.__name__}") from e
    save_check(db, p, res, user.name)
    audit(db, user, "satellite.check", pid, verdict=res["verdict"])
    db.commit()
    return res


def save_check(db: Session, p: Project, res: dict, by: str) -> SatelliteCheck:
    c = SatelliteCheck(project_id=p.id, method="sentinel2-did", verdict=res["verdict"],
                       metrics={k: v for k, v in res.items() if k not in ("verdict", "period_before", "period_after")},
                       period_before=res.get("period_before", ""), period_after=res.get("period_after", ""), created_by=by)
    db.add(c)
    return c


@router.post("/projects/{pid}/analyse-upload")
async def analyse_upload(pid: str, before: UploadFile = File(...), after: UploadFile = File(...), apply: bool = Form(False),
                         db: Session = Depends(get_db), user: User = Depends(require("officer"))) -> dict:
    p = get_project(db, pid)
    data = []
    for f in (before, after):
        b = await f.read(MAX_UPLOAD + 1)
        if len(b) > MAX_UPLOAD:
            raise HTTPException(413, "Each image must be under 15 MB")
        data.append(b)
    try:
        res = analyser.compare(*data)
    except Exception as e:  # noqa: BLE001 (bad or unsupported image)
        raise HTTPException(422, "Could not read the images; use PNG or JPEG of the same view") from e
    if apply:
        check = SatelliteCheck(project_id=p.id, method="upload-kmeans", verdict=res["verdict"], metrics=res, created_by=user.name)
        db.add(check)
        audit(db, user, "analyser.apply", pid, verdict=res["verdict"])
        db.commit()
    return res


@router.get("/audit")
def audit_log(limit: int = 200, db: Session = Depends(get_db), _: User = Depends(require("admin"))) -> list[dict]:
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000)))
    return [{"at": a.created_at.isoformat(), "actor": a.actor, "action": a.action, "project": a.project_id, "detail": a.detail}
            for a in rows]


# ---------- Mekina Value (DBE challenge 3) ----------
class ValueIn(BaseModel):
    family: str = Field(max_length=40)
    age: float = Field(ge=0, le=40)
    hours_per_year: float = Field(ge=0, le=8000)
    new_price_usd: float = Field(gt=0)
    origin: str = "unknown"
    condition: str = "average"
    region: str = "unknown"
    loan_birr: float = Field(gt=0)
    annual_rate: float = Field(ge=0, le=0.6)
    years: int = Field(ge=1, le=15)
    fx_birr_per_usd: float = Field(gt=0)
    birr_fall_per_year: float = Field(default=0.0, ge=-0.2, le=1)
    market_shock: float = Field(default=0.0, ge=-0.9, le=0.5)


_valuer = None


def get_valuer():
    """Trained once per process. Replace synthetic() with real price files when available."""
    global _valuer
    if _valuer is None:
        from pathlib import Path

        from .valuation.model import Valuer, load_ethiopia_prices, synthetic

        v = Valuer()
        real = Path(__file__).resolve().parent.parent / "data" / "ethiopia_prices.csv"
        data = load_ethiopia_prices(str(real)) if real.exists() else synthetic()
        v.report = v.fit(data) | {"data": "ethiopia_prices.csv" if real.exists() else "synthetic sample"}
        _valuer = v
    return _valuer


@router.post("/valuation")
def valuation(body: ValueIn, user: User = Depends(require("viewer"))) -> dict:
    v = get_valuer()
    m = body.model_dump()
    machine = {k: m[k] for k in ("family", "age", "hours_per_year", "new_price_usd", "origin", "condition", "region")}
    machine["hours"] = m["hours_per_year"] * m["age"]
    res = v.schedule(machine, m["loan_birr"], m["annual_rate"], m["years"], m["fx_birr_per_usd"],
                     m["birr_fall_per_year"], m["market_shock"])
    res["months"] = res["months"][::3] + ([res["months"][-1]] if len(res["months"]) % 3 != 1 else [])
    return res | {"model": v.report}
