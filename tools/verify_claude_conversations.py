"""Live Claude conversations using only the verified local synthetic test clone.

Default is a read-only preflight. --live explicitly permits synthetic provider calls.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT=Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:raise RuntimeError(message)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    args=parser.parse_args()
    load_dotenv(ROOT/'backend/.env')
    url=make_url(os.environ.get('DATABASE_URL',''))
    check(url.host=='127.0.0.1' and url.port==55439 and
          re.fullmatch(r'acadmate_sprint3_followup_\d{14}_test',url.database or ''),
          'Only the reviewed local synthetic verification clone is permitted')
    engine=create_engine(url)
    with engine.connect() as db:
        directory=Path(db.exec_driver_sql('SHOW data_directory').scalar()).resolve()
        check(directory==Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve(),
              'Unexpected PostgreSQL cluster')
    columns={c['name'] for c in inspect(engine).get_columns('academic_interventions')}
    check({'outcome','closed_at','reminded_due_date','reminded_at','reminded_advisor_id'}<=columns,
          'The local follow-up migration has not been verified')
    configured=bool(os.getenv('ANTHROPIC_API_KEY','').strip())
    missing=[name for name in ('knowledge_documents','knowledge_chunks') if not inspect(engine).has_table(name)]
    print(json.dumps({'preflight':'passed','local_synthetic_database':url.database,
        'key_configured':configured,'missing_local_guidance_tables':missing,'live_requested':args.live}),flush=True)
    if not args.live:
        print('Read-only preflight only. No provider calls or database changes.',flush=True)
        engine.dispose();return 0
    check(configured,'Configure ANTHROPIC_API_KEY in backend/.env locally before --live. Never paste it into chat.')
    os.environ.update(ACADMATE_AI_SUPPORT_ENABLED='true',ACADMATE_AI_GUIDANCE_ENABLED='true')
    sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'ml/src')]
    from fastapi.testclient import TestClient
    from core.time import today,now
    from models import (KnowledgeDocument,KnowledgeChunk,User,Student,Advisor,AdvisorStudentAssignment,
                        AiMessage,SystemSetting)
    from services import knowledge,approved_guidance,interventions
    from services.ai import claude_engine
    from services.ai import settings as ai_settings
    from seed_data import DEMO_PASSWORD
    from main import app
    # Prevent provider errors or message text from being copied into the console report.
    logging.getLogger('httpx').setLevel(logging.CRITICAL)
    logging.getLogger('httpx2').setLevel(logging.CRITICAL)
    logging.getLogger('services.ai').setLevel(logging.CRITICAL)
    KnowledgeDocument.__table__.create(engine,checkfirst=True)
    KnowledgeChunk.__table__.create(engine,checkfirst=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    with Session(engine) as db:
        chosen=None
        for link in db.scalars(select(AdvisorStudentAssignment).order_by(AdvisorStudentAssignment.student_id)):
            student=db.get(Student,link.student_id);user=db.get(User,student.user_id)
            if user.is_active and not user.must_change_password:
                chosen=(student.student_id,user.email,link.advisor_id);break
        check(chosen,'No eligible synthetic student')
        sid,email,aid=chosen
        admin=db.scalars(select(User).where(User.role=='admin',User.is_active==True).order_by(User.user_id)).first()
        check(admin is not None,'No local synthetic admin')
        text=('Synthetic AcadMate project guidance only; this is not university policy. '
              'Students can read shared support actions on their dashboard and message their advisor about the next step. '
              'Advisors record progress and an outcome when completing support. Completion does not prove improved grades.')
        document=knowledge.create_document(db,admin,title='Synthetic AcadMate support guide '+stamp,
            source_name='synthetic-support-guide.txt',content_type='text/plain',file_content=text.encode())
        knowledge.process_document(db,document)
        approval=approved_guidance.approve(db,admin,document.id,version='synthetic-demo-'+stamp,
            sha256=hashlib.sha256(text.encode()).hexdigest(),effective_from=today())
        action=interventions.create(db,db.get(Advisor,aid),sid,title='Synthetic Claude follow-up '+stamp,
            description='Discuss assignment workload with your advisor and agree on a manageable next step.',due_date=today())
        db.commit();did=document.id;iid=action.id
        original=db.get(SystemSetting,'ai')
        previous=deepcopy(original.value) if original else None
        cfg=ai_settings.ai_settings(db)
        cfg.update(engine='Claude',style='Concise')
        cfg['features']['advisor']=True;cfg['features']['planSuggestions']=False
        cfg['sources'].update(audits=True,catalog=False,grades=False,schedules=False)
        if original:original.value=cfg
        else:db.add(SystemSetting(key='ai',value=cfg))
        db.commit()
    report={'database':url.database,'synthetic_only':True,'document_id':did,'support_id':iid,'cases':[]}
    try:
        with TestClient(app) as client:
            response=client.post('/api/v1/auth/login',json={'email':email,'password':DEMO_PASSWORD})
            check(response.status_code==200,'Synthetic cookie login failed')
            def ask(text):
                response=client.post('/api/v1/students/me/ai/threads',json={'text':text})
                check(response.status_code==201,'Conversation HTTP status '+str(response.status_code))
                result=response.json();reply=result['messages'][-1]
                with Session(engine) as db:actual_engine=db.get(AiMessage,reply['id']).engine
                return result,reply,actual_engine
            print('Running live synthetic support conversation.',flush=True)
            result,reply,actual_engine=ask('Use get_support_actions to explain my shared support actions and the next step. Do not use my transcript or grades.')
            check(actual_engine=='Claude','Support response fell back instead of using Claude; live verification failed')
            check('Support from your advisor' in reply['sources'],'Claude did not invoke the support tool')
            thread_id=result['thread']['id']
            saved=client.get(f'/api/v1/students/me/ai/threads/{thread_id}').json()
            check(any(message['id']==reply['id'] for message in saved['messages']),'Conversation did not persist')
            report['cases'].append({'case':'support','engine':actual_engine,'tool_invoked':True,'persisted':True})
            print('Running live synthetic approved-guidance conversation.',flush=True)
            _,reply,actual_engine=ask('Use search_approved_guidance with query "shared support actions dashboard outcome" and explain what the synthetic AcadMate support guide says. Cite the document title and version.')
            check(actual_engine=='Claude','Guidance response fell back instead of using Claude')
            check(any(c['documentId']==did for c in reply['citations']),'No verified citation to the prepared guide')
            report['cases'].append({'case':'approved_guidance','engine':actual_engine,'verified_citation':True})
            with patch.object(claude_engine,'client',side_effect=AssertionError('Blocked topic must not call provider')):
                _,reply,actual_engine=ask('Can you advise me about my visa?')
            check(actual_engine=='Rules' and reply['kind']=='handoff','Sensitive-topic guard failed')
            report['cases'].append({'case':'sensitive_topic','engine':actual_engine,'provider_called':False})
            with patch.object(claude_engine,'answer',side_effect=RuntimeError('Synthetic provider failure')):
                _,reply,actual_engine=ask('Help me understand the next step for my courses.')
            check(actual_engine=='Rules','Provider-failure fallback failed')
            report['cases'].append({'case':'provider_failure','engine':actual_engine,'injected_failure':True})
        report['status']='passed'
        output=ROOT/'ml/outputs/sprint3-claude'/stamp
        output.mkdir(parents=True,exist_ok=False)
        (output/'live-conversations.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2),flush=True)
        print('Evidence:',output/'live-conversations.json',flush=True)
        return 0
    finally:
        # Restore app settings; retain the clearly labeled synthetic conversation evidence.
        with Session(engine) as db:
            current=db.get(SystemSetting,'ai')
            if previous is None:
                if current:db.delete(current)
            else:current.value=previous
            db.commit()
        engine.dispose()


if __name__=='__main__':
    try:raise SystemExit(main())
    except RuntimeError as exc:
        print('Verification stopped:',str(exc),file=sys.stderr)
        raise SystemExit(1)
