"""Real frozen inference across the upgraded clone's active synthetic enrollments."""
import httpx,psycopg,json
from datetime import timedelta, timezone
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
import argparse
parser=argparse.ArgumentParser()
parser.add_argument('--report',type=Path,required=True)
report=parser.parse_args().report.resolve()
name=json.loads(report.read_text())['target']
assert name.startswith('acadmate_candidate_upgrade_') and name.endswith('_test')
with psycopg.connect('postgresql://acadmate_demo@127.0.0.1:55439/'+name,options='-c default_transaction_read_only=on') as db:
    rows=db.execute("SELECT u.email,e.enrollment_id,o.starts_at FROM enrollments e JOIN advisor_student_assignments a ON a.student_id=e.student_id JOIN advisors d ON d.advisor_id=a.advisor_id JOIN users u ON u.user_id=d.user_id JOIN risk_enrollment_offerings l ON l.enrollment_id=e.enrollment_id JOIN risk_course_offerings o ON o.id=l.offering_id WHERE e.status='in_progress' ORDER BY u.email,e.enrollment_id").fetchall()
counts=Counter();active_email=None;results=[]
with httpx.Client(base_url='http://127.0.0.1:8013',timeout=60) as client:
    for email,eid,start in rows:
        if email!=active_email:
            client.cookies.clear()
            assert client.post('/api/v1/auth/login',json={'email':email,'password':'Acadmate!2026'}).status_code==200
            active_email=email
        cutoff=(start.astimezone(timezone.utc).date()+timedelta(days=28)).isoformat()+'T23:59:59.999999Z'
        response=client.get(f'/api/v1/research/database/enrollments/{eid}/risk-assessment',params={'cutoff':cutoff})
        assert response.status_code==200,(eid,response.status_code,response.text[:100])
        result=response.json();assert result['as_of_day']==28,(eid,result.get('as_of_day'));probability=result.get('research_risk_probability');counts[result['status']]+=1
        if result['status']=='scored_research_demo':
            assert isinstance(probability,(int,float)) and 0<=probability<=1
            assert len(result['top_factors'])==3
        else: assert probability is None
        results.append({'enrollment_id':eid,'status':result['status'],'reason':result.get('reason')})
output={'active_enrollments':len(rows),'status_counts':dict(counts),'real_artifact_inference':True,
    'cutoff':'course day 28','external_provider_calls':False,'results':results}
(report.parent/'inference-acceptance.json').write_text(json.dumps(output,indent=2))
print({k:v for k,v in output.items() if k!='results'})
