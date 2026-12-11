from datetime import datetime
import logging,os
from fastapi import APIRouter,Depends,Path,Query
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select,text
from sqlalchemy.orm import Session
from database import SessionLocal
from core.deps import get_current_advisor, advisor_can_see
from core.errors import ApiError
from models import Advisor, AdvisorStudentAssignment
from .models import Base
from .service import assessment,insights,MissingEnrollment,InvalidCutoff

router=APIRouter(prefix='/api/v1/research/database',tags=['Synthetic database research'])

def enabled():
    if os.getenv('ACADMATE_RISK_MVP_ENABLED','').lower()!='true':
        from fastapi import HTTPException
        raise HTTPException(503,'Synthetic database demo disabled')

def read_db():
    enabled()
    try:
        # Authentication has its own session. Start the risk snapshot before
        # any source/assignment reads, rather than changing an active auth transaction.
        with SessionLocal() as db:
            db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
            db.execute(text('SET TRANSACTION READ ONLY'))
            yield db
    except Exception as exc:
        from fastapi import HTTPException
        if isinstance(exc, (HTTPException, RequestValidationError, ApiError)):
            raise
        logging.getLogger(__name__).exception('Academic risk database unavailable')
        raise HTTPException(status_code=503, detail='Academic risk database unavailable') from None


def error(code,message):return JSONResponse(status_code=code,content={'error':{'code':'NOT_FOUND' if code==404 else 'INVALID_CUTOFF','message':message,'details':[]}})

def authorize_student(db, advisor, student_id):
    students = Base.metadata.tables['students'].c
    exists = db.scalar(select(students.student_id).where(students.student_id == student_id))
    if exists is None:
        raise MissingEnrollment()
    advisor_can_see(db, advisor.advisor_id, student_id)


@router.get('/students')
def students(advisor: Advisor = Depends(get_current_advisor), db=Depends(read_db)):
    t = Base.metadata.tables['students']
    assignments = AdvisorStudentAssignment.__table__
    query = (select(t.c.student_id, t.c.name)
             .join(assignments, assignments.c.student_id == t.c.student_id)
             .where(assignments.c.advisor_id == advisor.advisor_id)
             .order_by(t.c.student_id))
    return {'students': [dict(row) for row in db.execute(query).mappings()]}


@router.get('/students/{student_id}/insights')
def student_insights(student_id: int = Path(gt=0),
                     advisor: Advisor = Depends(get_current_advisor), db=Depends(read_db)):
    try:
        authorize_student(db, advisor, student_id)
        return insights(db, student_id)
    except MissingEnrollment:
        return error(404, 'Synthetic student not found')


@router.get('/enrollments/{enrollment_id}/risk-assessment')
def risk_assessment(enrollment_id: int = Path(gt=0), cutoff: datetime = Query(...),
                    advisor: Advisor = Depends(get_current_advisor), db=Depends(read_db)):
    try:
        enrollments = Base.metadata.tables['enrollments'].c
        student_id = db.scalar(select(enrollments.student_id).where(
            enrollments.enrollment_id == enrollment_id))
        if student_id is None:
            raise MissingEnrollment()
        authorize_student(db, advisor, student_id)
        return assessment(db, enrollment_id, cutoff)
    except ApiError:
        raise
    except MissingEnrollment:
        return error(404, 'Synthetic enrollment not found')
    except InvalidCutoff as exc:
        return error(422, str(exc))
    except Exception:
        logging.getLogger(__name__).exception('Frozen inference failed')
        return JSONResponse(status_code=503, content={'error': {
            'code': 'RESEARCH_DEMO_UNAVAILABLE', 'message': 'Research inference unavailable', 'details': []}})
