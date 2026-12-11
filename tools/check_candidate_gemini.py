"""Scoped, read-only live Gemini check for the explicitly authorized synthetic student."""
import argparse
from pathlib import Path
import os, sys, json
from datetime import datetime, timezone
from dotenv import dotenv_values
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--live',action='store_true',help='Send only the authorized synthetic context to Google Gemini')
parser.add_argument('--case', choices=('degree_progress','missing_course','missing_policy'))
args=parser.parse_args()
if not args.live:
 print('No provider call. Pass --live only after explicit authorization for this synthetic context.');raise SystemExit(0)
ROOT=Path(__file__).resolve().parents[1]
private=dotenv_values(Path(r'C:\Users\nhesv\Documents\AcadMate-Team-Sprint3\backend\.env'))
assert private.get('GEMINI_API_KEY'), 'Private Gemini key is not configured'
os.environ.update(GEMINI_API_KEY=private['GEMINI_API_KEY'],GEMINI_MODEL=private.get('GEMINI_MODEL') or 'gemini-3.5-flash-lite',ANTHROPIC_API_KEY='',DATABASE_URL='postgresql+psycopg://acadmate_demo@127.0.0.1:55439/acadmate_candidate_upgrade_20261211011117_test',ACADMATE_TODAY='2027-02-16',ACADMATE_AI_SUPPORT_ENABLED='true',ACADMATE_AI_GUIDANCE_ENABLED='true')
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'ml/src')]
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from models import Student
from services.ai import context, _answer
from services.ai.settings import ai_settings
engine=create_engine(os.environ['DATABASE_URL'])
results=[]
with Session(engine) as db:
 db.connection().exec_driver_sql('SET TRANSACTION READ ONLY')
 student=db.get(Student,101)
 assert student and student.name=='Santos Shel'
 cfg=ai_settings(db);cfg['engine']='Gemini';cfg['sources']['schedules']=False
 cases=[('degree_progress','What degree requirements do I still need to complete? Distinguish earned credits, current courses and remaining requirements. Do not approve a plan.'),('missing_course','What is my grade in CS999? Check the records and say if that course information is missing.'),('missing_policy','What is the approved university policy for replacing a failed course grade when I repeat it?')]
 if args.case: cases=[case for case in cases if case[0]==args.case]
 for name,prompt in cases:
  ctx=context.build(db,student,cfg)
  assert ctx['engine']=='Gemini'
  result=_answer(db,student,prompt,ctx,[], 'Synthetic student verification')
  row={'case':name,'engine':result.get('engine'),'kind':result.get('kind'),'text':result.get('text'),'payload':result.get('payload')}
  results.append(row)
  print(json.dumps(row,default=str),flush=True)
 db.rollback()
engine.dispose()
output=ROOT/'ml/outputs/candidate-gemini'/datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
output.mkdir(parents=True,exist_ok=False)
(output/'report.json').write_text(json.dumps({'student_id':101,'read_only':True,'external_destination':'Google Gemini','cases':results},default=str,indent=2),encoding='utf-8')
print('Evidence:',output)
