"""Generated catalog documents (spec 39 §4.5): one Markdown document per program built from the *published* catalog
(spec 33 tables, never catalog_drafts). A new version is stored only when the text changed. Generated documents are
approved automatically, because the catalog was approved when an admin published it."""
import logging
from datetime import date

from sqlalchemy.orm import Session

from core.time import today
from models import (Course, CourseOffering, CoursePrerequisite, KnowledgeDocument, KnowledgeVersion, Program,
                    ProgramRequirement, Term, User)
from services import audit
from services.catalog import catalog_year
from services.knowledge import documents

log = logging.getLogger(__name__)


def _credits(value) -> str:
    return f"{float(value):g}" if value is not None else "?"


def catalog_markdown(db: Session, program: Program) -> str:
    courses = {c.course_id: c for c in db.query(Course).filter(Course.is_active.isnot(False))}
    prereqs: dict[int, list[str]] = {}
    for row in db.query(CoursePrerequisite):
        if row.prerequisite_id in courses:
            prereqs.setdefault(row.course_id, []).append(courses[row.prerequisite_id].course_code)
    terms = {t.id: t for t in db.query(Term)}
    offered: dict[int, list[Term]] = {}
    for row in db.query(CourseOffering):
        if row.term_id in terms:
            offered.setdefault(row.course_id, []).append(terms[row.term_id])
    requirements = (db.query(ProgramRequirement).filter(ProgramRequirement.program_id == program.program_id)
                    .order_by(ProgramRequirement.sort, ProgramRequirement.requirement_id).all())
    year = program.catalog_year or catalog_year(db)

    lines = [f"# {program.program_name} course catalog {year}", "",
             f"This is the published course catalog for {program.program_name} ({year}). The program requires "
             f"{_credits(program.total_required_credits)} credits.", "", "## Degree requirements", ""]
    for req in requirements:
        eligible = [courses[i].course_code for i in (req.eligible_courses_ids or []) if i in courses]
        lines.append(f"### {req.group_name}")
        lines.append(f"Complete {req.required_courses} course{'s' if req.required_courses != 1 else ''} "
                     f"({_credits(req.required_credits)} credits) from: {', '.join(eligible) or 'no courses listed'}."
                     + (" Courses in this group need advisor approval." if req.requires_approval else ""))
        lines.append("")
    lines += ["## Courses", ""]
    for course in sorted(courses.values(), key=lambda c: c.course_code):
        lines.append(f"### {course.course_code} · {course.course_name}")
        parts = [f"{course.course_code} {course.course_name} is a {_credits(course.credits)}-credit "
                 f"{(course.type or 'course').lower()} course."]
        if course.description:
            parts.append(course.description.strip())
        codes = sorted(prereqs.get(course.course_id, []))
        parts.append(f"Prerequisites: {', '.join(codes)}." if codes else "Prerequisites: none.")
        when = sorted(offered.get(course.course_id, []), key=lambda t: t.start_date or date.max)
        upcoming = [t.name for t in when if not t.end_date or t.end_date >= today()]
        parts.append(f"Offered in: {', '.join(upcoming)}." if upcoming else "Not currently scheduled.")
        lines.append(" ".join(parts))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def sync_catalog(db: Session, actor: User | None, ip: str | None = None) -> dict:
    """Creates or refreshes the generated catalog document of every program. Returns the rows and how many changed."""
    changed, rows = 0, []
    for program in db.query(Program).order_by(Program.program_id):
        key = f"catalog:{program.program_id}"
        text = catalog_markdown(db, program).encode("utf-8")
        filename = f"catalog-{program.program_id}.md"
        doc = db.query(KnowledgeDocument).filter(KnowledgeDocument.system_key == key).one_or_none()
        title = f"{program.program_name} course catalog {program.catalog_year or catalog_year(db)}"
        if doc is None:
            doc = documents.create(db, actor, text, filename,
                                   {"title": title, "category": "catalog", "audience": "all", "owner": "Registrar",
                                    "approve": True}, ip=ip, kind="markdown", system_key=key)
            changed += 1
        else:
            current = db.get(KnowledgeVersion, doc.current_version_id) if doc.current_version_id else None
            if current is None or current.sha256 != documents.sha256(text):
                documents.add_version(db, actor, doc, text, filename, approve=True, ip=ip, kind="markdown", system=True)
                changed += 1
            if doc.title != title:
                doc.title = title
                db.commit()
        rows.append(doc)
    audit.record(db, actor, "knowledge.sync", f"Synced the course catalog into the knowledge base ({changed} changed)",
                 ("knowledge", rows[0].id) if rows else None, {"changed": [None, changed]}, ip=ip)
    db.commit()
    return {"documents": rows, "changed": changed}


def sync_after_publish(db: Session, actor: User, ip: str | None = None) -> None:
    """Called after a catalog publish commits. Best effort: a failure is logged and audited, never raised."""
    try:
        sync_catalog(db, actor, ip=ip)
    except Exception as exc:
        db.rollback()
        log.exception("Catalog sync into the knowledge base failed")
        audit.record(db, actor, "knowledge.sync", "Couldn't sync the course catalog into the knowledge base",
                     None, ip=ip, result="failed", error=str(exc))
        db.commit()
