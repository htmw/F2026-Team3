"""One-off migration for spec 40 (advisor AI assistant): AI threads get an owner user_id, student_id becomes the
optional subject, and flags record who asked. Idempotent: run `python scripts/migrate_ai_threads_user.py` once on an
existing database (the shared Neon one); a fresh `reset_db.py` database already has the new shape."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from database import engine  # noqa: E402


def _has_column(conn, table: str, column: str) -> bool:
    return conn.execute(text("SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                             "AND table_name = :t AND column_name = :c"), {"t": table, "c": column}).first() is not None


def migrate(bind=engine) -> list[str]:
    done = []
    with bind.begin() as conn:
        if not _has_column(conn, "ai_threads", "user_id"):
            conn.execute(text("ALTER TABLE ai_threads ADD COLUMN user_id INTEGER "
                              "REFERENCES users(user_id) ON DELETE CASCADE"))
            conn.execute(text("UPDATE ai_threads t SET user_id = s.user_id FROM students s "
                              "WHERE s.student_id = t.student_id"))
            conn.execute(text("DELETE FROM ai_threads WHERE user_id IS NULL"))  # students without a user
            conn.execute(text("ALTER TABLE ai_threads ALTER COLUMN user_id SET NOT NULL"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_ai_threads_user_id ON ai_threads (user_id)"))
            done.append("ai_threads.user_id")
        nullable = conn.execute(text("SELECT is_nullable FROM information_schema.columns WHERE table_schema = "
                                     "current_schema() AND table_name = 'ai_threads' AND column_name = 'student_id'")
                                ).scalar()
        if nullable == "NO":
            conn.execute(text("ALTER TABLE ai_threads ALTER COLUMN student_id DROP NOT NULL"))
            done.append("ai_threads.student_id nullable")
        if not _has_column(conn, "ai_flags", "user_id"):
            conn.execute(text("ALTER TABLE ai_flags ADD COLUMN user_id INTEGER "
                              "REFERENCES users(user_id) ON DELETE SET NULL"))
            conn.execute(text("UPDATE ai_flags f SET user_id = s.user_id FROM students s "
                              "WHERE s.student_id = f.student_id AND f.source = 'student'"))
            done.append("ai_flags.user_id")
    return done


if __name__ == "__main__":
    changes = migrate()
    print("Migrated: " + ", ".join(changes) if changes else "Nothing to migrate.")
