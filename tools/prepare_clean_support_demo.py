"""Create a clean local presentation clone; never edit the verification source."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import psycopg
from psycopg import sql
from verify_followup_postgres import BASE, BIN, CLUSTER, fingerprint

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'acadmate_sprint3_followup_20261118183805_test'
FIXTURES = {
    1: ('Legacy completed support', 'Existing record must survive unchanged'),
    2: ('PostgreSQL verification follow-up', 'Review the assignment workload together.'),
    3: ('Concurrent reminder test', 'Synthetic verification only.'),
    4: ('Rollback reminder test', 'Synthetic verification only.'),
    5: ('Daily CLI verification', 'Synthetic check only.'),
    6: ('Synthetic Gemini follow-up 20261118211744', 'Discuss assignment workload with your advisor and agree on a manageable next step.'),
}

def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    target = 'acadmate_sprint3_clean_demo_' + stamp
    output = ROOT / 'ml/outputs/clean-support-demo' / stamp
    with psycopg.connect(BASE + SOURCE, options='-c default_transaction_read_only=on') as source:
        assert Path(source.execute('SHOW data_directory').fetchone()[0]).resolve() == CLUSTER
        rows = source.execute('SELECT id,title,description FROM academic_interventions WHERE student_id=101 AND id=ANY(%s) ORDER BY id', (list(FIXTURES),)).fetchall()
        assert {id_: (title, description) for id_, title, description in rows} == FIXTURES, 'Fixture identity changed; stop for review'
    before = fingerprint(SOURCE)
    assert before['students']['count'] == 100 and before['enrollments']['count'] == 800
    output.mkdir(parents=True, exist_ok=False)
    dump = output / 'preserved-verification.dump'
    subprocess.run([str(BIN/'pg_dump.exe'), '-h','127.0.0.1','-p','55439','-U','acadmate_demo','-Fc','--no-owner','--no-acl','-f',str(dump), SOURCE], check=True)
    with psycopg.connect(BASE+'postgres', autocommit=True) as admin:
        assert Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve() == CLUSTER
        assert not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s',(target,)).fetchone()
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target)))
    subprocess.run([str(BIN/'pg_restore.exe'), '-h','127.0.0.1','-p','55439','-U','acadmate_demo','--no-owner','--no-acl','-d',target,str(dump)], check=True)
    with psycopg.connect(BASE+target) as clone:
        assert clone.execute('SELECT current_database()').fetchone()[0] == target
        rows = clone.execute('SELECT id,title,description FROM academic_interventions WHERE student_id=101 AND id=ANY(%s) FOR UPDATE', (list(FIXTURES),)).fetchall()
        assert {id_: (title, description) for id_, title, description in rows} == FIXTURES
        clone.execute('DELETE FROM academic_interventions WHERE student_id=101 AND id=ANY(%s)', (list(FIXTURES),))
        remaining = clone.execute('SELECT id,title,status FROM academic_interventions WHERE student_id=101 ORDER BY id').fetchall()
        assert any(title == 'Discuss CS620 activity and next steps' for _,title,_ in remaining)
    assert fingerprint(target) == before, 'Academic records changed'
    assert fingerprint(SOURCE) == before, 'Source academic records changed'
    with psycopg.connect(BASE+SOURCE, options='-c default_transaction_read_only=on') as source:
        assert source.execute('SELECT count(*) FROM academic_interventions WHERE student_id=101 AND id=ANY(%s)', (list(FIXTURES),)).fetchone()[0] == 6
    report = {'source_preserved': SOURCE, 'target': target, 'academic_fingerprints_match': True,
              'excluded_fixture_ids_in_clone_only': list(FIXTURES), 'remaining_support': remaining,
              'dump_sha256': hashlib.sha256(dump.read_bytes()).hexdigest(),
              'limitation': 'Historical messages and audit records are retained unchanged; this cleans the support list only.'}
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
    print('Report:',output/'report.json')

if __name__ == '__main__': main()
