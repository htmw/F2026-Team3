"""Run pytest only on a NEW guarded local database; never reuse a demo or shared DB."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
import psycopg
from psycopg import sql

ROOT=Path(__file__).resolve().parents[1]
ORIGINAL=Path(r'C:\Users\nhesv\Documents\AcadMate-Team')
BASE='postgresql://acadmate_demo@127.0.0.1:55439/'


def main():
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    target='acadmate_sprint3_regression_'+stamp+'_test'
    cluster=ORIGINAL/'ml/outputs/pg-risk-mvp'
    with psycopg.connect(BASE+'postgres',autocommit=True) as db:
        if Path(db.execute('SHOW data_directory').fetchone()[0]).resolve()!=cluster.resolve():
            raise RuntimeError('Unexpected PostgreSQL cluster')
        if db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(target,)).fetchone():
            raise RuntimeError('Refusing to reuse a database')
        db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target)))
    config=json.loads((ROOT/'ml/configs/FINAL_EXPERIMENT_V1.json').read_text())
    for relative,key in [('ml/outputs/baselines-v1/logistic_regression.joblib','model_sha256'),
                         ('ml/outputs/calibration-v1/calibration_maps.joblib','maps_sha256')]:
        raw=(ORIGINAL/relative).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=config[key]:
            raise RuntimeError('Original artifact checksum mismatch')
        destination=ROOT/relative
        if destination.exists() and destination.read_bytes()!=raw:
            raise RuntimeError('Refusing to replace different artifacts')
        destination.parent.mkdir(parents=True,exist_ok=True)
        if not destination.exists(): destination.write_bytes(raw)
    output=ROOT/'ml/outputs/sprint3-postgres'/stamp
    output.mkdir(parents=True,exist_ok=False)
    env=dict(os.environ)
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', DATABASE_URL=(BASE+'acadmate_sprint3_unused').replace('postgresql://','postgresql+psycopg://'),
               TEST_DATABASE_URL=(BASE+target).replace('postgresql://','postgresql+psycopg://'),
               PYTHONPATH=str(ROOT/'backend')+';'+str(ROOT/'ml/src'),
               ACADMATE_ARTIFACT_ROOT=str(ORIGINAL),RUN_RESEARCH_ARTIFACT_SMOKE='true',
               RUN_RISK_DB_TESTS='false',ACADMATE_AI_SUPPORT_ENABLED='false',ACADMATE_AI_GUIDANCE_ENABLED='false',
               GEMINI_API_KEY='', ANTHROPIC_API_KEY='')
    targets=sys.argv[1:] or ['backend/tests']
    command=[sys.executable,'-B','-m','pytest',*targets,'-q','-p','no:cacheprovider',
             '--junitxml='+str(output/'backend-regression.xml')]
    with (output/'backend-regression.log').open('w',encoding='utf-8') as log:
        result=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    (output/'run.json').write_text(json.dumps({'database':target,'exit_code':result.returncode,'junit':str(output/'backend-regression.xml')},indent=2)+'\n')
    print(json.dumps({'database':target,'exit_code':result.returncode,'log':str(output/'backend-regression.log')},indent=2))
    print('\n'.join((output/'backend-regression.log').read_text(encoding='utf-8', errors='replace').splitlines()[-35:]))
    return result.returncode


if __name__=='__main__':
    raise SystemExit(main())
