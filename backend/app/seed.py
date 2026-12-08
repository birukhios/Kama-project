import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Project

log = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parent.parent / "data"


def seed(db: Session) -> int:
    added = 0
    for f in ("sites.json", "sample_portfolio.json"):
        for row in json.loads((DATA / f).read_text()):
            if db.scalar(select(Project.id).where(Project.id == row["id"])):
                continue
            db.add(Project(**row))
            added += 1
    db.commit()
    log.info("Seeded %d projects", added)
    return added
