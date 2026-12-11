"""Adds the knowledge base tables and demo documents (spec 39) to an existing database, such as the shared Neon one,
without touching anything else: create_all only creates missing tables, and seed documents that already exist (by
title) are skipped, so it is safe to run again. Run from backend/: python scripts/seed_knowledge.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from database import SessionLocal, engine  # noqa: E402
from models import Base, KnowledgeDocument  # noqa: E402
from seed_data import seed_knowledge  # noqa: E402
from services import settings as institution  # noqa: E402

KNOWLEDGE_TABLES = ["knowledge_documents", "knowledge_versions", "knowledge_chunks"]


def main() -> int:
    Base.metadata.create_all(bind=engine, tables=[Base.metadata.tables[name] for name in KNOWLEDGE_TABLES])
    with SessionLocal() as db:
        institution.apply_time_zone(db)
        before = db.query(KnowledgeDocument).count()
        seed_knowledge(db)  # skips documents that already exist, so a second run adds nothing
        for table in KNOWLEDGE_TABLES:  # past the fixed ids, so uploads never collide with them
            db.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)"))
        db.commit()
        after = db.query(KnowledgeDocument).count()
        print(f"Knowledge base: {after} documents ({after - before} added).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
