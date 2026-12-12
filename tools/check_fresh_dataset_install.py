"""Verify CSV integrity and a fresh install on a NEW disposable local database only."""
import csv,json,os,sys,hashlib
from pathlib import Path
from datetime import datetime,timezone,timedelta
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[1]
os.environ['DATABASE_URL']='postgresql+psycopg://acadmate_demo@127.0.0.1:55439/acadmate_unused'
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'ml/src')]
from sqlalchemy import create_engine,text
from sqlalchemy.orm import Session
from risk_mvp.generate import generate,load,ACADEMIC_TABLES

EXPECTED=dict(zip(ACADEMIC_TABLES,(105,100,4,1,30,800,100,3)))
def validate_csvs():
    tables={name:list(csv.DictReader((ROOT/'data/synthetic'/f'{name}.csv').open(encoding='utf-8-sig',newline=''))) for name in ACADEMIC_TABLES}
    assert {name:len(rows) for name,rows in tables.items()}==EXPECTED
    programs={r['program_id'] for r in tables['programs']}
    assert all(r['program_id'] in programs for name in ('students','program_requirements') for r in tables[name])
    users={r['user_id'] for r in tables['users']};students={r['student_id'] for r in tables['students']};advisors={r['advisor_id'] for r in tables['advisors']};courses={r['course_id'] for r in tables['courses']}
    assert all(r['user_id'] in users for name in ('students','advisors') for r in tables[name])
    assert all(r['student_id'] in students and r['advisor_id'] in advisors for r in tables['advisor_student_assignments'])
    assert len({r['student_id'] for r in tables['advisor_student_assignments']})==100
    assert all(r['student_id'] in students and r['course_id'] in courses and r['status'] in {'completed','in_progress','failed','withdrawn'} for r in tables['enrollments'])
    assert all('eligible_course_ids' in r and 'course_ids' not in r for r in tables['program_requirements'])
    return tables

def main():
    tables=validate_csvs()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S');target='acadmate_risk_demo_fresh_'+stamp+'_test'
    base='postgresql://acadmate_demo@127.0.0.1:55439/'
    with psycopg.connect(base+'postgres',autocommit=True) as admin:
        assert Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve()==Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
        assert not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s',(target,)).fetchone()
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target)))
    bundle=generate();engine=create_engine((base+target).replace('postgresql://','postgresql+psycopg://'))
    load(engine,bundle)
    with engine.connect() as db:
        counts={name:db.execute(text('SELECT count(*) FROM '+name)).scalar() for name in ACADEMIC_TABLES}
        assert counts==EXPECTED
        assert db.execute(text('SELECT count(*) FROM users WHERE first_name IS NULL OR is_active IS NULL OR mfa_enabled IS NULL')).scalar()==0
        assert db.execute(text('SELECT count(*) FROM ai_threads')).scalar()==0
        assert db.execute(text('SELECT count(*) FROM advisor_student_assignments GROUP BY advisor_id ORDER BY advisor_id')).scalars().all()==[25,25,25,25]
        groups=db.execute(text('SELECT required_courses,credits_per_course,required_credits,eligible_courses_ids FROM program_requirements')).all()
        assert all(count*weight==credits and eligible for count,weight,credits,eligible in groups)
    from risk_mvp.service import assessment
    with Session(engine) as session:
        eid,start=session.execute(text("SELECT l.enrollment_id,o.starts_at FROM risk_enrollment_offerings l JOIN risk_course_offerings o ON o.id=l.offering_id JOIN enrollments e ON e.enrollment_id=l.enrollment_id WHERE e.status='in_progress' AND l.pattern!='feed_gap' ORDER BY l.enrollment_id LIMIT 1")).one()
        cutoff=datetime.combine(start.astimezone(timezone.utc).date()+timedelta(days=28),datetime.max.time(),timezone.utc)
        scored=assessment(session,eid,cutoff)
        assert scored['status']=='scored_research_demo',scored.get('reason')
        assert scored['as_of_day']==28 and 0<=scored['research_risk_probability']<=1
        assert len(scored['top_factors'])==3
    try:load(engine,bundle)
    except ValueError as exc:assert 'nonempty' in str(exc)
    else:raise AssertionError('Nonempty database was accepted')
    engine.dispose()
    output=ROOT/'ml/outputs/fresh-dataset-install'/stamp;output.mkdir(parents=True)
    result={'passed':True,'database':target,'counts':counts,'real_frozen_inference':True,'four_equal_caseloads':True,'unrelated_tables_empty':True,'nonempty_reload_refused':True,'csv_hashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'data/synthetic').glob('*.csv')}}
    (output/'report.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
