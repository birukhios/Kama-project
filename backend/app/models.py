"""Database tables.

Geometry is stored as GeoJSON so the same schema runs on SQLite (tests, laptops)
and PostgreSQL/PostGIS (production). A PostGIS column can be added later for spatial queries.
"""
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # "loan" (bank borrower) or "site" (public site)
    name: Mapped[str] = mapped_column(String(200))
    sector: Mapped[str] = mapped_column(String(100))
    region: Mapped[str] = mapped_column(String(100))
    place: Mapped[str] = mapped_column(String(200), default="")
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    location_exact: Mapped[bool] = mapped_column(default=False)
    geometry: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # GeoJSON polygon of the site
    # Loan fields (empty for public sites)
    loan_m_birr: Mapped[float | None] = mapped_column(Float, nullable=True)
    disbursed_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    planned_progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    behaviour: Mapped[dict] = mapped_column(JSON, default=dict)  # late days, report delay, ...
    context: Mapped[dict] = mapped_column(JSON, default=dict)  # security level, price change, fx
    # Public site fields
    public_status: Mapped[str] = mapped_column(String(16), default="")  # op | risk | stalled
    status_text: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    is_sample: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    checks: Mapped[list["SatelliteCheck"]] = relationship(back_populates="project", order_by="SatelliteCheck.created_at.desc()")
    verdicts: Mapped[list["Verdict"]] = relationship(back_populates="project", order_by="Verdict.created_at.desc()")
    notes: Mapped[list["Note"]] = relationship(back_populates="project", order_by="Note.created_at.desc()")


class SatelliteCheck(Base):
    """One automatic or uploaded-image change analysis."""

    __tablename__ = "satellite_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    method: Mapped[str] = mapped_column(String(32))  # sentinel2-did | upload-kmeans
    verdict: Mapped[str] = mapped_column(String(16))  # progress | none | unclear | no-data
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    period_before: Mapped[str] = mapped_column(String(40), default="")
    period_after: Mapped[str] = mapped_column(String(40), default="")
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    project: Mapped[Project] = relationship(back_populates="checks")


class Verdict(Base):
    """An officer's judgement of the imagery. Overrides automatic checks."""

    __tablename__ = "verdicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    value: Mapped[str] = mapped_column(String(16))  # progress | none | unclear
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    project: Mapped[Project] = relationship(back_populates="verdicts")


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    project: Mapped[Project] = relationship(back_populates="notes")


class AuditLog(Base):
    """Append-only record of every change, for model-risk and regulatory review."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
