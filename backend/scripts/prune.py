"""Deletes audit events and AI conversations older than the retention settings (spec 36/37) and grade snapshots
older than 180 days (spec 41). Run daily from
backend/: python scripts/prune.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import SessionLocal  # noqa: E402
from services import audit, settings  # noqa: E402
from services.ai import retention  # noqa: E402
from services.early_alerts import service as early_alerts  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        settings.apply_time_zone(db)
        events = audit.prune(db)
        threads = retention.prune_threads(db)
        snapshots = early_alerts.prune_snapshots(db)
        db.commit()
    print(f"Deleted {events} audit event{'' if events == 1 else 's'} and {threads} AI "
          f"conversation{'' if threads == 1 else 's'} and {snapshots} grade snapshot{'' if snapshots == 1 else 's'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
