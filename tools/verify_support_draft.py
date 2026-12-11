"""Verify drafting against the isolated synthetic clone without persisting an action."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    load_dotenv(ROOT / 'backend/.env')
    url = make_url(os.environ['DATABASE_URL'])
    assert (url.host, url.port, url.database) == ('127.0.0.1', 55439, 'acadmate_sprint3_followup_20261118183805_test')
    sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'ml/src')]
    from models import Advisor, AdvisorStudentAssignment, AcademicIntervention, Message, AuditEvent
    from services.support_drafts import draft
    engine = create_engine(url)
    with Session(engine) as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert Path(db.execute(text('SHOW data_directory')).scalar()).resolve() == Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
        assignment = db.get(AdvisorStudentAssignment, 101)
        advisor = db.get(Advisor, assignment.advisor_id)
        assert advisor
        print('Read-only synthetic draft preflight passed.', flush=True)
        if not args.live:
            return
        count = lambda: [db.query(model).count() for model in (AcademicIntervention, Message, AuditEvent)]
        before = count()
        result = draft(db, advisor, 101)
        assert result.requires_review and result.provider == 'Gemini'
        assert count() == before
        output = ROOT / 'ml/outputs/sprint3-gemini' / datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
        output.mkdir(parents=True, exist_ok=False)
        report = {'result': result.model_dump(by_alias=True), 'read_only': True, 'record_counts_unchanged': True}
        (output / 'support-draft.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2), flush=True)
        print('Evidence: ' + str(output / 'support-draft.json'))


if __name__ == '__main__':
    main()
