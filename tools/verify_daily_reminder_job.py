"""Exercise the actual daily CLI twice, only in a named local verification clone."""
import argparse,json,os,re,subprocess,sys
from pathlib import Path
from datetime import timedelta
import psycopg

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--database',required=True);args=p.parse_args()
    if not re.fullmatch(r'acadmate_sprint3_followup_\d{14}_test',args.database):raise RuntimeError('Unexpected target')
    root=Path(__file__).resolve().parents[1]
    url='postgresql://acadmate_demo@127.0.0.1:55439/'+args.database
    with psycopg.connect(url) as db:
        if Path(db.execute('SHOW data_directory').fetchone()[0]).resolve()!=Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve():raise RuntimeError('Unexpected cluster')
    os.environ.update(DATABASE_URL=url.replace('postgresql://','postgresql+psycopg://'),ACADMATE_TODAY='2027-02-16')
    sys.path[:0]=[str(root/'backend'),str(root/'ml/src')]
    from sqlalchemy import create_engine,select,func
    from sqlalchemy.orm import Session
    from models import AdvisorStudentAssignment,Advisor,Message
    from services.interventions import create
    from core.time import today
    from verify_followup_postgres import fingerprint
    engine=create_engine(os.environ['DATABASE_URL']);before=fingerprint(args.database)
    with Session(engine) as db:
        link=db.scalars(select(AdvisorStudentAssignment).order_by(AdvisorStudentAssignment.student_id)).first()
        create(db,db.get(Advisor,link.advisor_id),link.student_id,title='Daily CLI verification',description='Synthetic check only.',due_date=today()+timedelta(days=1))
        db.commit()
        initial=db.scalar(select(func.count()).select_from(Message))
    env=dict(os.environ);env['PYTHONPATH']=str(root/'backend')+';'+str(root/'ml/src')
    counts=[];outputs=[]
    for _ in range(2):
        run=subprocess.run([sys.executable,'-B','backend/scripts/send_reminders.py'],cwd=root,env=env,capture_output=True,text=True,check=True)
        outputs.append(run.stdout.strip())
        with Session(engine) as db:counts.append(db.scalar(select(func.count()).select_from(Message)))
    assert counts[0]>=initial+2 and counts[1]==counts[0],counts
    assert '1 support action(s)' in outputs[0] and '0 support action(s)' in outputs[1],outputs
    assert fingerprint(args.database)==before
    report={'status':'passed','database':args.database,'actual_cli_runs':2,'outputs':outputs,
            'first_run_new_notices':counts[0]-initial,'second_run_new_notices':counts[1]-counts[0],
            'academic_fingerprint_preserved':True}
    directory=root/'ml/outputs/sprint3-postgres'/args.database.removeprefix('acadmate_sprint3_followup_').removesuffix('_test')
    (directory/'daily-job.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2));engine.dispose()

if __name__=='__main__':main()
