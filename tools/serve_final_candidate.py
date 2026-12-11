"""Serve the verified local clone with external AI providers disabled."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('surface',choices=('backend','frontend'))
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--demo-date',default='2027-02-16',help='Explicit synthetic snapshot clock (YYYY-MM-DD)')
    parser.add_argument('--gemini-env',type=Path,help='Opt-in private env file for an explicitly authorized live synthetic test; not copied')
    args=parser.parse_args()
    if args.gemini_env and args.surface != 'backend':
        parser.error('--gemini-env applies only to the backend')
    report=json.loads(args.report.read_text(encoding='utf-8'))
    target=report['target']
    if not target.startswith('acadmate_candidate_upgrade_') or not target.endswith('_test'):
        raise RuntimeError('Only a verified disposable candidate database is allowed')
    if not all(report.get(k) for k in ('original_records_preserved','source_unchanged','rollback_restores_original')):
        raise RuntimeError('Upgrade verification has not passed')
    env=dict(os.environ)
    env.update(PYTHONPATH=str(ROOT/'backend')+';'+str(ROOT/'ml/src'),PYTHONUTF8='1',PYTHONIOENCODING='utf-8',GEMINI_API_KEY='',ANTHROPIC_API_KEY='')
    if args.gemini_env:
        from dotenv import dotenv_values
        private=dotenv_values(args.gemini_env)
        if not private.get('GEMINI_API_KEY'):
            raise RuntimeError('The private file has no Gemini key')
        env.update(GEMINI_API_KEY=private['GEMINI_API_KEY'],GEMINI_MODEL=private.get('GEMINI_MODEL') or 'gemini-3.5-flash-lite')
    if args.surface=='backend':
        env.update(DATABASE_URL='postgresql+psycopg://acadmate_demo@127.0.0.1:55439/'+target,
            SESSION_COOKIE='acadmate_candidate_8013',COOKIE_SECURE='false',DEMO_MODE='true',
            FRONTEND_ORIGIN='http://127.0.0.1:5175',ACADMATE_RISK_MVP_ENABLED='true',ACADMATE_ARTIFACT_ROOT=str(ROOT),
            ACADMATE_TODAY=args.demo_date,ACADMATE_AI_SUPPORT_ENABLED='true',ACADMATE_AI_GUIDANCE_ENABLED='true')
        command=[sys.executable,'-m','uvicorn','main:app','--app-dir','backend','--host','127.0.0.1','--port','8013']
        cwd=ROOT
    else:
        env.update(API_PROXY_TARGET='http://127.0.0.1:8013',VITE_API_URL='/api/v1')
        command=['npm.cmd','run','dev','--','--host','127.0.0.1','--port','5175','--strictPort']
        cwd=ROOT/'frontend'
    return subprocess.call(command,cwd=cwd,env=env)


if __name__=='__main__':raise SystemExit(main())
