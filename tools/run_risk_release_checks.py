"""Exercise opt-in risk database checks on a NEW local clone; never reuse a demo."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = Path(r"C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp").resolve()
BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")
BASE = "postgresql://acadmate_demo@127.0.0.1:55439/"
SOURCE = "acadmate_sprint3_clean_demo_20261209234133"
TABLES = ("users", "students", "advisors", "programs", "courses", "enrollments", "advisor_student_assignments", "program_requirements")


def fingerprint(name):
    result = {}
    with psycopg.connect(BASE+name, options="-c default_transaction_read_only=on") as db:
        if Path(db.execute("SHOW data_directory").fetchone()[0]).resolve() != CLUSTER:
            raise RuntimeError("Unexpected PostgreSQL cluster")
        for table in TABLES:
            values = db.execute(sql.SQL("SELECT to_jsonb(t)::text FROM {} t ORDER BY to_jsonb(t)::text").format(sql.Identifier(table))).fetchall()
            result[table] = {"count":len(values), "sha256":hashlib.sha256("\n".join(r[0] for r in values).encode()).hexdigest()}
    return result


def main():
    before = fingerprint(SOURCE)
    if before["students"]["count"] != 100 or before["enrollments"]["count"] != 800:
        raise RuntimeError("Unexpected source population; no clone created")
    from provision_ml_artifacts import verify
    verify(ROOT)  # Verify frozen sources and both artifacts before loading or cloning.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    target = "acadmate_risk_demo_release_"+stamp+"_test"
    output = ROOT/"ml/outputs/risk-release-checks"/stamp
    output.mkdir(parents=True, exist_ok=False)
    dump = output/"source-snapshot.dump"
    common = ["-h", "127.0.0.1", "-p", "55439", "-U", "acadmate_demo"]
    subprocess.run([str(BIN/"pg_dump.exe"), *common, "-Fc", "--no-owner", "--no-acl", "-f", str(dump), SOURCE], check=True)
    with psycopg.connect(BASE+"postgres", autocommit=True) as admin:
        if Path(admin.execute("SHOW data_directory").fetchone()[0]).resolve() != CLUSTER:
            raise RuntimeError("Unexpected PostgreSQL cluster")
        if admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (target,)).fetchone():
            raise RuntimeError("Refusing to reuse an existing database")
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    subprocess.run([str(BIN/"pg_restore.exe"), *common, "--exit-on-error", "--no-owner", "--no-acl", "-d", target, str(dump)], check=True)
    if fingerprint(target) != before:
        raise RuntimeError("Clone fingerprint mismatch")
    repairs = []
    with psycopg.connect(BASE+target) as clone:
        if clone.execute("SELECT current_database()").fetchone()[0] != target:
            raise RuntimeError("Unexpected clone target")
        for table, column in clone.execute("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public' AND column_default LIKE 'nextval(%%' ORDER BY table_name,column_name").fetchall():
            sequence = clone.execute("SELECT pg_get_serial_sequence(%s,%s)", (table,column)).fetchone()[0]
            if not sequence:
                continue
            maximum = clone.execute(sql.SQL("SELECT max({}) FROM {}").format(sql.Identifier(column),sql.Identifier(table))).fetchone()[0]
            current, called = clone.execute(sql.SQL("SELECT last_value,is_called FROM {}").format(sql.Identifier(*sequence.split('.')))).fetchone()
            if maximum is not None and (current < maximum or (current == maximum and not called)):
                clone.execute("SELECT setval(%s::regclass,%s,true)", (sequence,maximum))
                repairs.append({"table":table,"column":column,"previous":current,"maximum":maximum})
    env = dict(os.environ, DATABASE_URL=(BASE+target).replace("postgresql://", "postgresql+psycopg://"),
        ACADMATE_RISK_DATABASE_URL=(BASE+target).replace("postgresql://", "postgresql+psycopg://"),
        ACADMATE_ARTIFACT_ROOT=str(ROOT), RUN_RISK_DB_TESTS="true", ACADMATE_RISK_MVP_ENABLED="true",
        PYTHONPATH=str(ROOT/"backend")+";"+str(ROOT/"ml/src"), GEMINI_API_KEY="", ANTHROPIC_API_KEY="")
    runs = []
    for pattern in ("test_risk_mvp.py", "test_risk_schema_compatibility.py"):
        log = output/(pattern+".log")
        with log.open("w", encoding="utf-8") as stream:
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "backend/tests", "-p", pattern, "-v"], cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
        runs.append({"pattern":pattern, "exit_code":result.returncode, "log":str(log)})
        print(pattern+": exit "+str(result.returncode), flush=True)
        print("\n".join(log.read_text(encoding="utf-8").splitlines()[-12:]), flush=True)
    preserved = fingerprint(SOURCE) == before
    report = {"source":SOURCE, "target":target, "source_academic_records_preserved":preserved,
              "source_fingerprint":before, "clone_sequence_repairs":repairs, "runs":runs, "dump_sha256":hashlib.sha256(dump.read_bytes()).hexdigest()}
    (output/"report.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("Evidence: "+str(output), flush=True)
    return 0 if preserved and all(r["exit_code"] == 0 for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
