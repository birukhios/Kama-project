"""Owner ratings and reviews for Mekina Market.

Sign-up is a phone number and a nickname, with NO SMS check (demo mode, chosen by the product owner): anyone who
types a number gets that account. Add an SMS code before real launch.

Privacy: the phone number is never stored, only a keyed hash (HMAC with REVIEWS_SECRET), so the database can tell
"same person" without holding the number. Phone numbers typed into comments are masked. Anonymous reviews show
"Anonymous" publicly; the account link is kept only so a person can edit or delete their own review.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base, get_db

router = APIRouter(prefix="/api/cars", tags=["car reviews"])
SECRET = os.environ.get("REVIEWS_SECRET", "dev-only-change-me").encode()
ASPECTS = ("fuel", "reliability", "parts", "comfort", "resale")


def now() -> datetime:
    return datetime.now(UTC)


class CarUser(Base):
    __tablename__ = "car_users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    nickname: Mapped[str] = mapped_column(String(40))
    token_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CarReview(Base):
    __tablename__ = "car_reviews"
    __table_args__ = (UniqueConstraint("user_id", "model"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("car_users.id"), index=True)
    model: Mapped[str] = mapped_column(String(60), index=True)
    stars: Mapped[int] = mapped_column(Integer)
    fuel: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reliability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comfort: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resale: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    anonymous: Mapped[bool] = mapped_column(Boolean, default=False)
    owned: Mapped[str] = mapped_column(String(12), default="")  # owner / past owner / test drive
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------- helpers ----------
def normalize_phone(raw: str) -> str:
    """Ethiopian mobile numbers: 09xxxxxxxx, 07xxxxxxxx, 9xxxxxxxx, +2519xxxxxxxx, 2517xxxxxxxx -> +2519xxxxxxxx."""
    d = re.sub(r"\D", "", raw)
    if d.startswith("251"):
        d = d[3:]
    if d.startswith("0"):
        d = d[1:]
    if not re.fullmatch(r"[79]\d{8}", d):
        raise HTTPException(422, "Enter an Ethiopian mobile number, like 0911 234 567")
    return "+251" + d


def _h(value: str) -> str:
    return hmac.new(SECRET, value.encode(), hashlib.sha256).hexdigest()


PHONE_IN_TEXT = re.compile(r"(?:\+?251|0)?\s*[79](?:[\s-]?\d){8}")


def clean_comment(text: str) -> str:
    text = re.sub(r"\s+\n", "\n", text.strip())[:1000]
    return PHONE_IN_TEXT.sub("[number hidden]", text)


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, limit: int = 20, window: float = 600) -> None:
    """Simple per-IP limit for writes (in memory; use a shared store when running several servers)."""
    ip = request.client.host if request.client else "?"
    q, t = _hits[ip], time.monotonic()
    while q and t - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many tries. Please wait a few minutes.")
    q.append(t)


def current(authorization: str = Header(""), db: Session = Depends(get_db)) -> CarUser:
    token = authorization.removeprefix("Bearer ").strip()
    u = db.scalar(select(CarUser).where(CarUser.token_hash == _h(token))) if token else None
    if not u:
        raise HTTPException(401, "Sign in with your phone number first")
    return u


# ---------- schemas ----------
class RegisterIn(BaseModel):
    phone: str = Field(max_length=20)
    nickname: str = Field(min_length=2, max_length=40)

    @field_validator("nickname")
    @classmethod
    def no_number(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", v).strip()
        if PHONE_IN_TEXT.search(v):
            raise ValueError("Don't put a phone number in your name")
        return v


class ReviewIn(BaseModel):
    model: str = Field(min_length=1, max_length=60)
    stars: int = Field(ge=1, le=5)
    fuel: int | None = Field(None, ge=1, le=5)
    reliability: int | None = Field(None, ge=1, le=5)
    parts: int | None = Field(None, ge=1, le=5)
    comfort: int | None = Field(None, ge=1, le=5)
    resale: int | None = Field(None, ge=1, le=5)
    comment: str = Field("", max_length=1000)
    anonymous: bool = False
    owned: str = Field("", pattern="^(|owner|past owner|test drive)$")


def public(r: CarReview, u: CarUser, me: CarUser | None = None) -> dict:
    return {"id": r.id, "stars": r.stars, **{a: getattr(r, a) for a in ASPECTS}, "comment": r.comment,
            "name": "Anonymous" if r.anonymous else u.nickname, "anonymous": r.anonymous, "owned": r.owned,
            "date": r.updated_at.date().isoformat(), "mine": bool(me and me.id == u.id)}


def summary(rows: list[CarReview]) -> dict:
    n = len(rows)
    out = {"count": n, "avg": round(sum(r.stars for r in rows) / n, 1) if n else None,
           "dist": {s: sum(r.stars == s for r in rows) for s in range(5, 0, -1)}}
    for a in ASPECTS:
        v = [getattr(r, a) for r in rows if getattr(r, a)]
        out[a] = round(sum(v) / len(v), 1) if v else None
    return out


# ---------- routes ----------
@router.post("/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Sign up or sign back in with a phone number. Returns a token the site keeps on the phone."""
    rate_limit(request, limit=10)
    ph = _h(normalize_phone(body.phone))
    token = secrets.token_urlsafe(32)
    u = db.scalar(select(CarUser).where(CarUser.phone_hash == ph))
    if u:
        u.nickname, u.token_hash = body.nickname, _h(token)
    else:
        u = CarUser(phone_hash=ph, nickname=body.nickname, token_hash=_h(token))
        db.add(u)
    db.commit()
    return {"token": token, "nickname": u.nickname}


@router.get("/me")
def me(u: CarUser = Depends(current)) -> dict:
    return {"nickname": u.nickname}


@router.get("/ratings")
def ratings(db: Session = Depends(get_db)) -> dict:
    """Average stars and count for every model with a review (for cards and lists)."""
    q = db.execute(select(CarReview.model, func.avg(CarReview.stars), func.count()).group_by(CarReview.model))
    return {m: {"avg": round(float(a), 1), "count": int(n)} for m, a, n in q}


@router.get("/reviews")
def reviews(model: str, authorization: str = Header(""), db: Session = Depends(get_db)) -> dict:
    me_ = None
    if authorization:
        token = authorization.removeprefix("Bearer ").strip()
        me_ = db.scalar(select(CarUser).where(CarUser.token_hash == _h(token)))
    rows = db.execute(select(CarReview, CarUser).join(CarUser).where(CarReview.model == model)
                      .order_by(CarReview.updated_at.desc())).all()
    return {"summary": summary([r for r, _ in rows]), "reviews": [public(r, u, me_) for r, u in rows[:100]]}


@router.post("/reviews")
def write(body: ReviewIn, request: Request, u: CarUser = Depends(current), db: Session = Depends(get_db)) -> dict:
    """One review per person per model: writing again updates it."""
    rate_limit(request)
    r = db.scalar(select(CarReview).where(CarReview.user_id == u.id, CarReview.model == body.model))
    data = body.model_dump() | {"comment": clean_comment(body.comment), "updated_at": now()}
    if r:
        for k, v in data.items():
            setattr(r, k, v)
    else:
        r = CarReview(user_id=u.id, **data)
        db.add(r)
    db.commit()
    return public(r, u, u)


@router.delete("/reviews/{rid}")
def delete(rid: int, u: CarUser = Depends(current), db: Session = Depends(get_db)) -> dict:
    r = db.get(CarReview, rid)
    if not r or r.user_id != u.id:
        raise HTTPException(404, "Review not found")
    db.delete(r)
    db.commit()
    return {"deleted": rid}
