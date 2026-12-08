"""Scheduled satellite checks for every project (run as its own container).

    python -m app.worker          # runs on RADAR_SATELLITE_SCHEDULE_CRON
    python -m app.worker --once   # one pass, then exit (for cron jobs or testing)
"""
import logging
import sys
import time

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from .api import save_check
from .config import get_settings
from .db import Base, SessionLocal, engine
from .models import AuditLog, Project
from .satellite.service import run_check

log = logging.getLogger("radar.worker")


def run_all() -> dict:
    s = get_settings()
    done = failed = 0
    with SessionLocal() as db:
        for p in db.scalars(select(Project)).all():
            try:
                res = run_check(p.lat, p.lng, s)
                save_check(db, p, res, "scheduler")
                db.add(AuditLog(actor="scheduler", action="satellite.check", project_id=p.id, detail={"verdict": res["verdict"]}))
                db.commit()
                done += 1
            except Exception:  # keep going; one bad site must not stop the run
                db.rollback()
                failed += 1
                log.exception("Check failed for %s", p.id)
            time.sleep(1)  # be polite to the public catalogue
    log.info("Satellite run finished: %d ok, %d failed", done, failed)
    return {"ok": done, "failed": failed}


def main() -> None:
    logging.basicConfig(level=get_settings().log_level)
    Base.metadata.create_all(engine)
    if "--once" in sys.argv:
        run_all()
        return
    sched = BlockingScheduler(timezone="Africa/Addis_Ababa")
    sched.add_job(run_all, CronTrigger.from_crontab(get_settings().satellite_schedule_cron), max_instances=1, coalesce=True)
    log.info("Worker started; schedule %s", get_settings().satellite_schedule_cron)
    sched.start()


if __name__ == "__main__":
    main()
