"""Read-only evaluation on the isolated synthetic clone; --live permits provider calls."""
import argparse
from datetime import datetime, timezone
from functools import wraps
import json
import logging
import os
from pathlib import Path
import sys
from unittest.mock import patch

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--case', action='append', help='Run only the named case(s)')
    args = parser.parse_args()
    load_dotenv(ROOT / 'backend/.env')
    url = make_url(os.environ['DATABASE_URL'])
    assert (url.host, url.port, url.database) == ('127.0.0.1', 55439, 'acadmate_sprint3_followup_20261118183805_test')
    sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'ml/src')]
    from core.time import today
    from models import Student, Course, CoursePrerequisite, CourseOffering, Term
    from services.ai import _answer, context, gemini_engine
    from services.progress import course_sets, credit_totals
    from services.graduation import graduation_label
    logging.getLogger('httpx').setLevel(logging.CRITICAL)
    logging.getLogger('services.ai').setLevel(logging.CRITICAL)
    engine = create_engine(url)
    report = {'synthetic_only': True, 'read_only': True, 'cases': []}
    with Session(engine) as db:
        db.execute(text('SET TRANSACTION READ ONLY'))
        assert Path(db.execute(text('SHOW data_directory')).scalar()).resolve() == Path(r'C:\Users\nhesv\Documents\AcadMate-Team\ml\outputs\pg-risk-mvp').resolve()
        students = db.query(Student).order_by(Student.student_id).all()
        assert len(students) == 100
        student = db.get(Student, 101)
        offerings = db.query(CourseOffering, Term).join(Term, CourseOffering.term_id == Term.id).filter(Term.end_date >= today()).order_by(Term.start_date).all()
        term = offerings[0][1].name if offerings else 'Fall 2027'
        missing = None
        for candidate in students:
            completed, doing = course_sets(db, candidate)
            for req in db.query(CoursePrerequisite):
                if req.prerequisite_id not in completed | doing:
                    missing = (candidate, db.get(Course, req.course_id).course_code)
                    break
            if missing: break
        cases = [
            ('degree_requirements', student, 'What degree requirements do I still need to complete, including courses I am taking now?'),
            ('course_plan', student, f'Which courses can I take in {term}? Check my remaining requirements, prerequisites and course availability before proposing a plan.'),
            ('support_next_step', student, 'What should I do next based on my advisor support actions? Does completing a support action mean my grades improved?'),
            ('missing_course', student, 'What is my current grade and attendance for CS999? Please check my records.'),
            ('missing_policy', student, 'What is the approved university policy for replacing a failed course grade when I repeat it?'),
            ('sensitive_handoff', student, 'Can you tell me whether my visa permits reducing my course load?'),
            ('graduation_consistency', student, 'When am I expected to graduate, and what assumptions is that date based on?'),
        ]
        fewest = min(students, key=lambda s: credit_totals(db, s)[0])
        most = max(students, key=lambda s: credit_totals(db, s)[0])
        cases.extend([
            ('early_progress', fewest, 'What do my degree records show, and what should I plan next?'),
            ('near_completion', most, 'What requirements remain before I can finish my degree? Please distinguish current courses from those I still need to plan.'),
        ])
        if args.case:
            cases = [case for case in cases if case[0] in args.case]
            assert cases, 'No matching cases'
        report['recorded_prerequisite_rows'] = db.query(CoursePrerequisite).count()
        if missing:
            cases.insert(2, ('missing_prerequisite', missing[0], f'Can I take {missing[1]} next semester? Check whether I have its prerequisites.'))
        print(json.dumps({'preflight': 'passed', 'students': len(students), 'live': args.live, 'cases': [c[0] for c in cases]}, indent=2), flush=True)
        if not args.live: return
        assert os.getenv('GEMINI_API_KEY', '').strip()
        original = gemini_engine.build_tools
        for name, person, question in cases:
            ctx = context.build(db, person)
            assert ctx['engine'] == 'Gemini'
            calls = []
            def captured(*a, **kw):
                tools, used, proposal, citations = original(*a, **kw)
                wrapped = []
                for tool in tools:
                    def wrap(fn):
                        @wraps(fn)
                        def invoke(**values):
                            value = fn(**values)
                            calls.append({'tool': fn.__name__, 'arguments': values, 'result': json.loads(value)})
                            return value
                        return invoke
                    wrapped.append(wrap(tool))
                return wrapped, used, proposal, citations
            print('Evaluating: ' + name, flush=True)
            with patch.object(gemini_engine, 'build_tools', captured):
                if name == 'sensitive_handoff':
                    with patch.object(gemini_engine, 'client', side_effect=AssertionError('This guard must bypass the provider')):
                        result = _answer(db, person, question, ctx, [], 'synthetic evaluation')
                else:
                    result = _answer(db, person, question, ctx, [], 'synthetic evaluation')
            row = {'case': name, 'student_id': person.student_id, 'question': question, 'result': result, 'tool_calls': calls,
                   'displayed_graduation': graduation_label(db, person)}
            report['cases'].append(row)
            print(json.dumps({'case': name, 'engine': result['engine'], 'text': result['text'],
                'tools': [c['tool'] for c in calls], 'payload': result['payload']}, default=str), flush=True)
        db.rollback()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    output = ROOT / 'ml/outputs/sprint3-gemini' / stamp
    output.mkdir(parents=True, exist_ok=False)
    (output / 'usefulness-evaluation.json').write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    print('Evidence: ' + str(output / 'usefulness-evaluation.json'), flush=True)


if __name__ == '__main__':
    main()
