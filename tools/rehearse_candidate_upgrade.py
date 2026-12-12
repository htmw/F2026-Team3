"""Upgrade only a NEW local test clone; preserve source records and retain rollback backup.
Never uses DATABASE_URL or connects to a shared database. No seed/regeneration/provider calls.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone, date
import psycopg
from psycopg import sql
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "ml/src")]
from run_risk_release_checks import BASE, BIN, CLUSTER, SOURCE
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://acadmate_demo@127.0.0.1:55439/acadmate_unused")
from models import Base, KnowledgeDocument, KnowledgeVersion, KnowledgeChunk, SystemSetting, User
from services.knowledge.integrity import seal, verified
from services.knowledge.parsers import detect_type, ParseError


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def inventory(name, columns=None):
    result = {}
    with psycopg.connect(BASE + name, options="-c default_transaction_read_only=on") as db:
        if Path(db.execute("SHOW data_directory").fetchone()[0]).resolve() != CLUSTER:
            raise RuntimeError("Unexpected local cluster")
        if columns is None:
            columns = {}
            for table, column in db.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position"):
                columns.setdefault(table, []).append(column)
        for table, names in columns.items():
            fields = sql.SQL(',').join(map(sql.Identifier, names))
            rows = db.execute(sql.SQL("SELECT row_to_json(t)::text FROM (SELECT {} FROM {}) t ORDER BY row_to_json(t)::text").format(fields, sql.Identifier(table))).fetchall()
            result[table] = {"count": len(rows), "sha256": digest("\n".join(r[0] for r in rows).encode())}
    return columns, result


def guard(name):
    if not name.startswith("acadmate_candidate_upgrade_") or not name.endswith("_test"):
        raise RuntimeError("Only a disposable candidate-upgrade clone is allowed")


def upgrade(name):
    guard(name)
    engine = create_engine((BASE + name).replace("postgresql://", "postgresql+psycopg://"))
    report = {"versions_added": 0, "approvals_preserved": [], "review_required": []}
    with engine.begin() as conn:
        if Path(conn.execute(text("SHOW data_directory")).scalar()).resolve() != CLUSTER:
            raise RuntimeError("Unexpected cluster")
        inspector = inspect(conn)
        original = {t: {c['name'] for c in inspector.get_columns(t)} for t in inspector.get_table_names()}
        for column in (KnowledgeDocument.category, KnowledgeDocument.audience, KnowledgeDocument.approval_status):
            column.type.create(conn, checkfirst=True)
        additions = {
            "enrollments": {"lms_score": "NUMERIC(5,2)", "source": "VARCHAR(10) NOT NULL DEFAULT 'acadmate'"},
            "course_sections": {"source": "VARCHAR(10) NOT NULL DEFAULT 'acadmate'"},
            "assignments": {"source": "VARCHAR(10) NOT NULL DEFAULT 'acadmate'"},
            "assignment_submissions": {"lms_missing": "BOOLEAN NOT NULL DEFAULT false"},
            "knowledge_documents": {
                "category": "knowledge_category NOT NULL DEFAULT 'advising'", "audience": "knowledge_audience NOT NULL DEFAULT 'students'",
                "owner": "VARCHAR(120)", "source_url": "VARCHAR(500)", "effective_from": "DATE NOT NULL DEFAULT CURRENT_DATE",
                "effective_to": "DATE", "approval_status": "knowledge_approval NOT NULL DEFAULT 'draft'",
                "approved_by": "INTEGER REFERENCES users(user_id) ON DELETE SET NULL", "approved_at": "TIMESTAMPTZ",
                "current_version_id": "INTEGER", "system_key": "VARCHAR(60)"},
            "knowledge_chunks": {"version_id": "INTEGER", "heading": "VARCHAR(300)", "char_count": "INTEGER NOT NULL DEFAULT 0",
                "search_vector": "TSVECTOR GENERATED ALWAYS AS (to_tsvector('english',coalesce(heading,'') || ' ' || content)) STORED"},
            "ai_threads": {"user_id": "INTEGER REFERENCES users(user_id) ON DELETE CASCADE"},
            "ai_flags": {"user_id": "INTEGER REFERENCES users(user_id) ON DELETE SET NULL"}}
        for table, columns in additions.items():
            for column, ddl in columns.items():
                if column not in original[table]:
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {ddl}'))
        # Keep old byte/name columns and values, but permit new versioned uploads.
        for column in ('file_content', 'source_name'):
            if column in original['knowledge_documents']:
                conn.execute(text(f'ALTER TABLE knowledge_documents ALTER COLUMN {column} DROP NOT NULL'))
        Base.metadata.create_all(conn)
        conn.execute(text("UPDATE ai_threads t SET user_id=s.user_id FROM students s WHERE t.student_id=s.student_id AND t.user_id IS NULL"))
        if conn.execute(text("SELECT count(*) FROM ai_threads WHERE user_id IS NULL")).scalar():
            raise RuntimeError("Unmapped conversation owners; refusing to delete historical conversations")
        conn.execute(text("ALTER TABLE ai_threads ALTER COLUMN user_id SET NOT NULL"))
        conn.execute(text("ALTER TABLE ai_threads ALTER COLUMN student_id DROP NOT NULL"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_ai_threads_user_id ON ai_threads(user_id)"))
        conn.execute(text("UPDATE ai_flags f SET user_id=s.user_id FROM students s WHERE f.student_id=s.student_id AND f.source='student' AND f.user_id IS NULL"))
        db = Session(bind=conn)
        try:
            setting = db.get(SystemSetting, 'ai_knowledge_approvals')
            records = dict(setting.value or {}) if setting else {}
            legacy = conn.execute(text("SELECT id,source_name,content_type,file_content FROM knowledge_documents WHERE current_version_id IS NULL ORDER BY id")).mappings().all()
            for row in legacy:
                doc = db.get(KnowledgeDocument, row['id'])
                original_updated_at = doc.updated_at
                raw = bytes(row['file_content'])
                chunks = db.query(KnowledgeChunk).filter_by(document_id=doc.id).order_by(KnowledgeChunk.chunk_index).all()
                try:
                    kind = detect_type(row['source_name'], raw)
                except ParseError:
                    if doc.status != 'failed' or chunks or doc.chunk_count != 0:
                        raise
                    # Preserve unsupported legacy failures without treating them as usable.
                    kind = None
                version = KnowledgeVersion(document_id=doc.id, version=1, source_name=row['source_name'], content_type=kind,
                    size_bytes=len(raw), sha256=digest(raw), file_content=raw, status=doc.status, chunk_count=doc.chunk_count,
                    error_message=doc.error_message, uploaded_by=doc.uploaded_by, created_at=doc.created_at)
                db.add(version); db.flush()
                doc.current_version_id = version.id
                for chunk in chunks:
                    chunk.version_id = version.id; chunk.char_count = len(chunk.content)
                db.flush()
                record = records.get(str(doc.id))
                old_chunk_hash = digest(json.dumps([(c.chunk_index,c.content) for c in chunks],ensure_ascii=False).encode('utf-8'))
                valid = bool(record and record.get('title') == doc.title and record.get('version') and record.get('sha256') == version.sha256
                    and record.get('chunks_sha256') == old_chunk_hash and record.get('audiences') == ['student']
                    and record.get('approved_by') and db.get(User,record['approved_by']) and doc.status == 'ready'
                    and chunks and len(chunks)==doc.chunk_count)
                try:
                    if valid:
                        valid = date.fromisoformat(record['approved_on']) <= date.today()
                        start = date.fromisoformat(record['effective_from'])
                        end = date.fromisoformat(record['effective_until']) if record.get('effective_until') else None
                        valid = valid and (end is None or end >= start)
                except (KeyError, ValueError, TypeError):
                    valid = False
                if valid:
                    doc.approval_status='approved'; doc.approved_by=record['approved_by']
                    doc.approved_at=datetime.combine(date.fromisoformat(record['approved_on']),datetime.min.time(),timezone.utc)
                    doc.effective_from=start; doc.effective_to=end
                    seal(db,doc)
                    records[str(doc.id)]={**record,'version_id':version.id}
                    report['approvals_preserved'].append(doc.id)
                else:
                    report['review_required'].append(doc.id)
                db.flush()
                conn.execute(text('UPDATE knowledge_documents SET updated_at=:stamp WHERE id=:id'), {'stamp':original_updated_at,'id':doc.id})
                report['versions_added']+=1
            if setting and report['versions_added']:
                setting.value=records
            db.flush()
        finally:
            db.close()
        conn.execute(text("ALTER TABLE knowledge_chunks ALTER COLUMN version_id SET NOT NULL"))
        constraints=inspect(conn).get_unique_constraints('knowledge_chunks')
        for constraint in constraints:
            if constraint['column_names']==['document_id','chunk_index']:
                quoted=conn.dialect.identifier_preparer.quote(constraint['name'])
                conn.execute(text(f'ALTER TABLE knowledge_chunks DROP CONSTRAINT {quoted}'))
        for command in (
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_knowledge_chunk_version_index ON knowledge_chunks(version_id,chunk_index)",
            "CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_search ON knowledge_chunks USING gin(search_vector)",
            "CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_version_id ON knowledge_chunks(version_id)",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_knowledge_documents_system_key ON knowledge_documents(system_key)"):
            conn.execute(text(command))
        existing_fk={x['name'] for x in inspect(conn).get_foreign_keys('knowledge_documents')}
        if 'fk_knowledge_documents_current_version' not in existing_fk:
            conn.execute(text("ALTER TABLE knowledge_documents ADD CONSTRAINT fk_knowledge_documents_current_version FOREIGN KEY(current_version_id) REFERENCES knowledge_versions(id) ON DELETE SET NULL"))
        existing_fk={x['name'] for x in inspect(conn).get_foreign_keys('knowledge_chunks')}
        if 'fk_knowledge_chunks_version' not in existing_fk:
            conn.execute(text("ALTER TABLE knowledge_chunks ADD CONSTRAINT fk_knowledge_chunks_version FOREIGN KEY(version_id) REFERENCES knowledge_versions(id) ON DELETE CASCADE"))
        conn.execute(text("ALTER TYPE import_type ADD VALUE IF NOT EXISTS 'attendance'"))
    # Repair lagging imported-ID sequences only on this new clone.
    repairs=[]
    with psycopg.connect(BASE+name) as db:
        for table,column in db.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' AND column_default LIKE 'nextval(%%' ORDER BY table_name,column_name"):
            seq=db.execute('SELECT pg_get_serial_sequence(%s,%s)',(table,column)).fetchone()[0]
            if not seq: continue
            maximum=db.execute(sql.SQL('SELECT max({}) FROM {}').format(sql.Identifier(column),sql.Identifier(table))).fetchone()[0]
            current,called=db.execute(sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier(*seq.split('.')))).fetchone()
            if maximum is not None and (current<maximum or current==maximum and not called):
                db.execute('SELECT setval(%s::regclass,%s,true)',(seq,maximum));repairs.append(table+'.'+column)
    report['sequence_repairs']=repairs
    engine.dispose()
    return report


def create_database(name):
    guard(name)
    with psycopg.connect(BASE+'postgres',autocommit=True) as db:
        if Path(db.execute('SHOW data_directory').fetchone()[0]).resolve()!=CLUSTER: raise RuntimeError('Unexpected cluster')
        if db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(name,)).fetchone(): raise RuntimeError('Refusing to reuse database')
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))


def verify_legacy_approval_cases(name):
    """Synthetic migration fixtures only, in a separately restored disposable clone."""
    guard(name)
    from psycopg.types.json import Jsonb
    ids=[]
    with psycopg.connect(BASE+name) as db:
        admin=db.execute("SELECT user_id FROM users WHERE role='admin' ORDER BY user_id LIMIT 1").fetchone()[0]
        first=db.execute('SELECT coalesce(max(id),0)+1 FROM knowledge_documents').fetchone()[0]
        chunk_id=db.execute('SELECT coalesce(max(id),0)+1 FROM knowledge_chunks').fetchone()[0]
        setting=db.execute("SELECT value FROM system_settings WHERE key='ai_knowledge_approvals'").fetchone()
        approvals=dict(setting[0] or {}) if setting else {}
        for offset,case in enumerate(('verified','tampered','unapproved','future_approval')):
            did=first+offset; ids.append(did)
            title='Migration fixture '+case
            content='Synthetic tutoring guidance: students may discuss assignment questions with their assigned advisor.'
            raw=content.encode()
            db.execute("INSERT INTO knowledge_documents(id,title,source_name,content_type,file_content,status,chunk_count,uploaded_by,created_at,updated_at) VALUES(%s,%s,'migration-fixture.txt','text/plain',%s,'ready',1,%s,now(),now())",(did,title,raw,admin))
            db.execute("INSERT INTO knowledge_chunks(id,document_id,chunk_index,content,created_at) VALUES(%s,%s,0,%s,now())",(chunk_id+offset,did,content))
            if case!='unapproved':
                approvals[str(did)]={'document_id':did,'title':title,'version':'fixture-v1','sha256':digest(raw),
                    'chunks_sha256':digest(json.dumps([(0,content)],ensure_ascii=False).encode()),'approved_by':admin,
                    'approved_on':date.today().isoformat(),'effective_from':date.today().isoformat(),
                    'effective_until':None,'audiences':['student']}
                if case=='tampered': approvals[str(did)]['sha256']='0'*64
                if case=='future_approval': approvals[str(did)]['approved_on']='2099-01-01'
        db.execute("INSERT INTO system_settings(key,value,updated_at) VALUES('ai_knowledge_approvals',%s,now()) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(Jsonb(approvals),))
    result=upgrade(name)
    engine=create_engine((BASE+name).replace('postgresql://','postgresql+psycopg://'))
    with Session(engine) as db:
        assert verified(db,ids[0]),'Verified legacy approval was lost'
        for did in ids[1:]: assert not verified(db,did),'Unverified source gained approval'
        current=db.get(KnowledgeVersion,db.get(KnowledgeDocument,ids[0]).current_version_id)
        assert digest(current.file_content)==current.sha256
    engine.dispose()
    return {'verified_approval_preserved':True,'tampered_source_excluded':True,'unapproved_source_stays_draft':True,
            'future_approval_excluded':True,'versions_added':result['versions_added']}


def main():
    columns,before=inventory(SOURCE)
    if before['students']['count']!=100 or before['enrollments']['count']!=800: raise RuntimeError('Unexpected population')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    target='acadmate_candidate_upgrade_'+stamp+'_test'
    output=ROOT/'ml/outputs/candidate-upgrade'/stamp;output.mkdir(parents=True,exist_ok=False)
    backup=output/'before.dump'
    common=['-h','127.0.0.1','-p','55439','-U','acadmate_demo']
    subprocess.run([str(BIN/'pg_dump.exe'),*common,'-Fc','--no-owner','--no-acl','-f',str(backup),SOURCE],check=True)
    create_database(target)
    subprocess.run([str(BIN/'pg_restore.exe'),*common,'--exit-on-error','--no-owner','--no-acl','-d',target,str(backup)],check=True)
    if inventory(target,columns)[1]!=before:raise RuntimeError('Clone differs from source')
    report={'source':SOURCE,'target':target,'backup_sha256':digest(backup.read_bytes()),'before':before}
    report['upgrade']=upgrade(target)
    report['repeat']=upgrade(target)
    # Added enrollment columns change complete-row hashes, so compare all original columns.
    after=inventory(target,columns)[1]
    allowed={'system_settings'}  # only verified legacy approval records may gain version_id
    differences=[t for t in before if before[t]!=after[t] and t not in allowed]
    if differences: raise RuntimeError('Original records changed: '+','.join(differences))
    rollback=target.removesuffix('_test')+'_rollback_test';create_database(rollback)
    subprocess.run([str(BIN/'pg_restore.exe'),*common,'--exit-on-error','--no-owner','--no-acl','-d',rollback,str(backup)],check=True)
    fixtures=target.removesuffix('_test')+'_fixtures_test';create_database(fixtures)
    subprocess.run([str(BIN/'pg_restore.exe'),*common,'--exit-on-error','--no-owner','--no-acl','-d',fixtures,str(backup)],check=True)
    report['legacy_approval_cases']=verify_legacy_approval_cases(fixtures)
    report.update(original_records_preserved=not differences,source_unchanged=inventory(SOURCE,columns)[1]==before,
        rollback_database=rollback,rollback_restores_original=inventory(rollback,columns)[1]==before,after=after)
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('before','after')},indent=2))
    print('Evidence: '+str(output))
    return 0 if report['source_unchanged'] and report['rollback_restores_original'] else 1


if __name__=='__main__':raise SystemExit(main())
