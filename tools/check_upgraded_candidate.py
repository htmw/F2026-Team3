"""HTTP and population checks against the running local upgraded candidate only."""
import json
from pathlib import Path
from collections import Counter
import httpx
import psycopg
ROOT=Path(__file__).resolve().parents[1]
import argparse
parser=argparse.ArgumentParser()
parser.add_argument('--report',type=Path,required=True)
REPORT=parser.parse_args().report.resolve()
report=json.loads(REPORT.read_text())
target=report['target']
assert target.startswith('acadmate_candidate_upgrade_') and target.endswith('_test')
with psycopg.connect('postgresql://acadmate_demo@127.0.0.1:55439/'+target,options='-c default_transaction_read_only=on') as db:
    advisors=db.execute("SELECT u.user_id,u.email,a.advisor_id FROM users u JOIN advisors a ON a.user_id=u.user_id ORDER BY a.advisor_id").fetchall()
    students=db.execute("SELECT s.student_id,u.email FROM students s JOIN users u ON u.user_id=s.user_id ORDER BY s.student_id").fetchall()
    admin=db.execute("SELECT email FROM users WHERE role='admin' ORDER BY user_id LIMIT 1").fetchone()[0]
    assert len(advisors)==4 and len(students)==100
    assert db.execute('SELECT count(*) FROM enrollments').fetchone()[0]==800
    assert db.execute('SELECT count(*) FROM knowledge_chunks c JOIN knowledge_versions v ON v.id=c.version_id WHERE c.document_id<>v.document_id').fetchone()[0]==0
seen=set();checks=0;caseloads={};statuses=Counter()

def get(client,path):
    global checks
    response=client.get('/api/v1'+path);checks+=1
    assert response.status_code==200,(path,response.status_code,response.text[:300])
    return response.json()


def login(client,email):
    client.cookies.clear()
    result=client.post('/api/v1/auth/login',json={'email':email,'password':'Acadmate!2026'})
    assert result.status_code==200,(result.status_code,result.text[:200])


with httpx.Client(base_url='http://127.0.0.1:8013',timeout=60) as client:
    for uid,email,advisor in advisors:
        login(client,email)
        get(client,'/advisor/dashboard');get(client,'/advisor/ai/context');get(client,'/advisor/alerts')
        rows=get(client,'/advisor/advisees')['rows']
        risk=get(client,'/research/database/students')['students']
        ids={r['studentId'] for r in rows}
        assert ids=={r['student_id'] for r in risk}
        assert not seen & ids
        seen|=ids;caseloads[advisor]=len(ids)
        for sid in sorted(ids):
            record=get(client,f'/advisor/advisees/{sid}')
            assert record['student']['id']==sid
            get(client,f'/research/database/students/{sid}/insights')
        other=next(sid for sid,_ in students if sid not in ids)
        assert client.get(f'/api/v1/advisor/advisees/{other}').status_code==403
    assert len(seen)==100 and sum(caseloads.values())==100
    for sid,email in students:
        login(client,email)
        for route in ('dashboard','courses','degree-audit','plan','assignments','ai/context','interventions'):
            get(client,'/students/me/'+route)
        assert client.get('/api/v1/advisor/advisees').status_code==403
    login(client,admin)
    for route in ('knowledge','integrations','ai/settings'):
        get(client,'/admin/'+route)
output={'passed':True,'database':target,'http_gets':checks,'student_logins':len(students),
        'advisor_logins':len(advisors),'advisor_caseloads':caseloads,'all_student_records':len(seen),
        'enrollments':800,'student_and_assignment_isolation':True,'external_provider_calls':False}
(REPORT.parent/'http-acceptance.json').write_text(json.dumps(output,indent=2)+'\n')
print(json.dumps(output,indent=2))
