"""Read-only real Gemini concern checks against existing synthetic records."""
import argparse
from datetime import datetime, time, timezone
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
    from models import Advisor, AdvisorStudentAssignment, Enrollment, AcademicIntervention, Message, AuditEvent
    from risk_mvp.service import extract
    from schemas.interventions import SupportConcernIn
    from services.support_drafts import draft
    from core.errors import ApiError
    from services.ai import gemini_engine
    from unittest.mock import patch
    engine = create_engine(url)
    from core.time import today
    cutoff = datetime.combine(today(), time.max, timezone.utc)
    selected = {}
    with Session(engine) as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert Path(db.execute(text('SHOW data_directory')).scalar()).resolve() == Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
        for enrollment in db.query(Enrollment).filter(Enrollment.status == 'in_progress').order_by(Enrollment.enrollment_id):
            link = db.get(AdvisorStudentAssignment, enrollment.student_id)
            if link is None: continue
            row = extract(db, enrollment.enrollment_id, cutoff)
            ev = row.get('evidence') or {}
            kinds = []
            if row['status'] != 'ready': kinds.append('insufficient_data')
            else:
                if ev.get('engagement_change') is not None and ev['engagement_change'] < 0: kinds.append('engagement_decline')
                if ev.get('overdue_assignments', 0) > 0: kinds.append('missed_submissions')
            for kind in kinds:
                selected.setdefault(kind, (enrollment.student_id, enrollment.enrollment_id, link.advisor_id, cutoff.isoformat()))
            if len(selected) == 3: break
        if 'insufficient_data' not in selected:
            earlier = datetime(2027, 1, 1, 23, 59, 59, 999999, timezone.utc)
            for enrollment in db.query(Enrollment).filter(Enrollment.status == 'in_progress').order_by(Enrollment.enrollment_id):
                link = db.get(AdvisorStudentAssignment, enrollment.student_id)
                if link and extract(db, enrollment.enrollment_id, earlier)['status'] != 'ready':
                    selected['insufficient_data'] = (enrollment.student_id, enrollment.enrollment_id, link.advisor_id, earlier.isoformat())
                    break
        print('Observed cases:', selected, flush=True)
        assert len(selected) == 3, 'Existing data does not cover all requested cases; no records were generated.'
        print(json.dumps({'preflight': 'passed', 'cases': selected}, indent=2), flush=True)
        if not args.live: return
        count = lambda: [db.query(model).count() for model in (AcademicIntervention, Message, AuditEvent)]
        before = count()
        report = {'cases': [], 'read_only': True}
        for kind, (sid, eid, aid, review_date) in selected.items():
            selection = SupportConcernIn(enrollment_id=eid, kind=kind, cutoff=datetime.fromisoformat(review_date))
            advisor = db.get(Advisor, aid)
            if kind == 'insufficient_data':
                with patch.object(gemini_engine, 'client', side_effect=AssertionError('Insufficient evidence must not invoke Gemini')):
                    try:
                        draft(db, advisor, sid, selected=selection)
                        raise AssertionError('Incomplete source data incorrectly generated a draft')
                    except ApiError as exc:
                        assert exc.code == 'SUPPORT_CONCERN_INCOMPLETE'
                        result = {'status': exc.status, 'code': exc.code, 'provider_called': False}
            else:
                result = draft(db, advisor, sid, selected=selection).model_dump(by_alias=True)
            report['cases'].append({'case': kind, 'student_id': sid, 'enrollment_id': eid, 'result': result})
            print(json.dumps(report['cases'][-1], indent=2), flush=True)
        assert count() == before
        report['record_counts_unchanged'] = True
        output = ROOT / 'ml/outputs/sprint3-gemini' / datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
        output.mkdir(parents=True, exist_ok=False)
        (output / 'concern-drafts.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Evidence:', output / 'concern-drafts.json')


if __name__ == '__main__': main()
