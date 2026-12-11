"""Concurrent support checks only against a prior, guarded local verification clone."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from pathlib import Path
import re
import sys
from threading import Barrier
from unittest.mock import patch
import psycopg


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',required=True)
    args=parser.parse_args()
    if not re.fullmatch(r'acadmate_sprint3_followup_\d{14}_test',args.database):
        raise RuntimeError('Only a dedicated followup verification clone is allowed')
    root=Path(__file__).resolve().parents[1]
    url='postgresql://acadmate_demo@127.0.0.1:55439/'+args.database
    with psycopg.connect(url) as db:
        actual=Path(db.execute('SHOW data_directory').fetchone()[0]).resolve()
        expected=Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
        assert actual==expected
    os.environ.update(DATABASE_URL=url.replace('postgresql://','postgresql+psycopg://'),ACADMATE_TODAY='2027-02-16')
    sys.path[:0]=[str(root/'backend'),str(root/'ml/src')]
    from sqlalchemy import create_engine,select,func
    from sqlalchemy.orm import Session
    from sqlalchemy.exc import DBAPIError
    from models import AdvisorStudentAssignment,Advisor,AcademicIntervention,Message
    from services import interventions,reminders
    from core.time import today
    from verify_followup_postgres import fingerprint
    engine=create_engine(os.environ['DATABASE_URL'])
    before=fingerprint(args.database)
    with Session(engine) as db:
        link=db.scalars(select(AdvisorStudentAssignment).order_by(AdvisorStudentAssignment.student_id)).first()
        sid,aid=link.student_id,link.advisor_id
        action=interventions.create(db,db.get(Advisor,aid),sid,title='Concurrent reminder test',
                                   description='Synthetic verification only.',due_date=today()+timedelta(days=1))
        db.commit();iid=action.id
        baseline=db.scalar(select(func.count()).select_from(Message))
    def run(barrier=None):
        with Session(engine) as db:
            if barrier:barrier.wait(timeout=10)
            n=reminders.send_support_reminders(db)
            db.commit()
            return n
    with Session(engine) as holder,ThreadPoolExecutor(max_workers=2) as pool:
        holder.scalar(select(AcademicIntervention).where(AcademicIntervention.id==iid).with_for_update())
        assert pool.submit(run).result(timeout=15)==0,'Locked support row was not skipped'
        holder.rollback()
        barrier=Barrier(2)
        results=sorted([future.result(timeout=20) for future in [pool.submit(run,barrier),pool.submit(run,barrier)]])
        assert results==[0,1],results
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Message))==baseline+2
        assert db.get(AcademicIntervention,iid).reminded_at is not None
    # A failure after the first real notice must roll back the notice and marker.
    with Session(engine) as db:
        item=interventions.create(db,db.get(Advisor,aid),sid,title='Rollback reminder test',
                                 description='Synthetic verification only.',due_date=today())
        db.commit();failure_id=item.id
        baseline=db.scalar(select(func.count()).select_from(Message))
    real_notify=reminders.messages.notify
    calls=0
    def fail_second(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==2:raise RuntimeError('Synthetic second-recipient failure')
        return real_notify(*args,**kwargs)
    with Session(engine) as db:
        try:
            with patch.object(reminders.messages,'notify',side_effect=fail_second):
                reminders.send_support_reminders(db)
        except RuntimeError:
            db.rollback()
        else:raise AssertionError('Expected the injected failure')
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Message))==baseline
        assert db.get(AcademicIntervention,failure_id).reminded_at is None
        assert reminders.send_support_reminders(db)==1
        db.commit()
        assert db.scalar(select(func.count()).select_from(Message))==baseline+2
    with engine.connect() as db:
        db.exec_driver_sql('SET TRANSACTION READ ONLY')
        try:db.exec_driver_sql('UPDATE academic_interventions SET title=title WHERE id=%s',(iid,))
        except DBAPIError as exc:assert exc.orig.sqlstate=='25006'
        else:raise AssertionError('Read-only transaction accepted a write')
        db.rollback()
    assert fingerprint(args.database)==before
    report={'status':'passed','database':args.database,'locked_row_skipped':True,
            'concurrent_worker_results':results,'one_notice_per_recipient':True,
            'partial_delivery_rollback':True,'retry_after_rollback':True,'postgres_read_only_enforced':True,
            'academic_fingerprint_preserved':True}
    directory=root/'ml/outputs/sprint3-postgres'/args.database.removeprefix('acadmate_sprint3_followup_').removesuffix('_test')
    (directory/'concurrency.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    engine.dispose()


if __name__=='__main__':main()
