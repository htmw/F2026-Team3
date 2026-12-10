"""Scheduled SIS / LMS sync (spec 41 Phase B): runs each connected integration whose schedule is due (hourly: an hour
after the last start; daily: once a day from 06:00 school time). No in-process scheduler, so several API workers never
run a sync twice; a sync already running is skipped. Run every 15 minutes from backend/ (Task Scheduler / cron):
python scripts/sync_integrations.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.errors import ApiError  # noqa: E402
from database import SessionLocal  # noqa: E402
from models import Integration  # noqa: E402
from services import integrations, settings  # noqa: E402
from services.sis import sync as sis_sync  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        settings.apply_time_zone(db)
        due = [row.id for row in db.query(Integration).filter(Integration.id.in_(integrations.SYNCED))
               if sis_sync.due(db, row)]
        db.rollback()
        if not due:
            print("No sync is due.")
        for integration_id in due:
            name = integrations.CARDS[integration_id][0]
            try:
                run = sis_sync.start(db, integration_id, None, "schedule")
            except ApiError as err:
                print(f"{name}: skipped ({err.message})")
                continue
            run = sis_sync.execute(db, run.id)
            counts = run.counts or {}
            print(f"{name}: {run.status}" + (f" ({run.error})" if run.error else
                                             f", {counts.get('created', 0)} created, {counts.get('updated', 0)} updated, "
                                             f"{len(run.skipped or [])} skipped"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
