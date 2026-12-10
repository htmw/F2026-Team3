"""Early alerts (spec 41): stores today's course scores, raises / escalates / resolves alerts with their notices and
emails, then sends the daily summaries for advisors who chose them. Run daily at 07:00 from backend/:
python scripts/evaluate_alerts.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import SessionLocal  # noqa: E402
from services import settings  # noqa: E402
from services.early_alerts import service as early_alerts  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        settings.apply_time_zone(db)
        snapshots = early_alerts.snapshot(db)
        db.commit()
        counts = early_alerts.evaluate(db)
        digests = early_alerts.daily_digest(db)
    print(f"Stored {snapshots} grade snapshot{'' if snapshots == 1 else 's'}.")
    print(f"Alerts: {counts['created']} new, {counts['escalated']} escalated, {counts['resolved']} resolved, "
          f"{counts['notified']} notified.")
    print(f"Sent {digests} daily summar{'y' if digests == 1 else 'ies'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
