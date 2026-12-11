"""Adds spec 41's tables (student_alerts, grade_snapshots, external_ids, sync_runs), its columns (source, lms_score,
lms_missing) and the "attendance" import type to an existing database without resetting it. Safe to run more than once. Run from backend/:
python scripts/add_alert_tables.py
(reset_db.py / the tests create everything from models.py, so they don't need this.)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from database import engine  # noqa: E402
from models import Base, ExternalId, GradeSnapshot, StudentAlert, SyncRun  # noqa: E402

COLUMNS = [
    "ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS lms_score NUMERIC(5, 2)",
    "ALTER TABLE enrollments ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'acadmate'",
    "ALTER TABLE course_sections ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'acadmate'",
    "ALTER TABLE assignments ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'acadmate'",
    "ALTER TABLE assignment_submissions ADD COLUMN IF NOT EXISTS lms_missing BOOLEAN NOT NULL DEFAULT false",
]


def main() -> int:
    Base.metadata.create_all(engine, tables=[StudentAlert.__table__, GradeSnapshot.__table__, ExternalId.__table__,
                                             SyncRun.__table__])
    with engine.begin() as conn:
        for sql in COLUMNS:
            conn.execute(text(sql))
    # ADD VALUE can't run inside a transaction block on older Postgres versions, so use autocommit.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ALTER TYPE import_type ADD VALUE IF NOT EXISTS 'attendance'"))
    print(f"Spec 41 tables, columns and the attendance import type are in place on {engine.url.database}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
