"""The advisors' AI assistant (spec 40 §4.5): the same threads, ratings and flags as the student advisor, owned by the
advisor's user. A thread may be about one of the advisor's advisees (studentId on create)."""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from core.deps import get_current_advisor
from database import get_db
from models import Advisor, User
from schemas.ai import (AdvisorAiContextOut, AdvisorAskIn, AskIn, CreateThreadOut, FlagIn, FlagOut, RatingIn, ReplyOut,
                        ThreadDetailOut, ThreadListOut)
from services import ai
from services.ai import context, threads

router = APIRouter(prefix="/api/v1/advisor/ai", tags=["AI assistant (advisors)"])


def _user(db: Session, advisor: Advisor) -> User:
    return db.get(User, advisor.user_id)


@router.get("/context", response_model=AdvisorAiContextOut)
def get_context(advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    return context.advisor_context(db, _user(db, advisor))


@router.get("/threads", response_model=ThreadListOut)
def list_threads(advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    return {"threads": threads.list_threads(db, _user(db, advisor))}


@router.delete("/threads", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_threads(advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    threads.delete_all(db, _user(db, advisor))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/threads", response_model=CreateThreadOut, status_code=status.HTTP_201_CREATED)
def create_thread(body: AdvisorAskIn, advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    thread, question, reply = ai.ask_as_advisor(db, advisor, body.text, student_id=body.student_id)
    return {"thread": threads.thread_out(thread),
            "messages": [threads.message_out(question), threads.message_out(reply)]}


@router.get("/threads/{thread_id}", response_model=ThreadDetailOut)
def get_thread(thread_id: int, advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    return threads.thread_detail(db, _user(db, advisor), thread_id)


@router.post("/threads/{thread_id}/messages", response_model=ReplyOut)
def ask_in_thread(thread_id: int, body: AskIn, advisor: Advisor = Depends(get_current_advisor),
                  db: Session = Depends(get_db)):
    _, question, reply = ai.ask_as_advisor(db, advisor, body.text, thread_id)
    return {"user_message": threads.message_out(question), "reply": threads.message_out(reply)}


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(thread_id: int, advisor: Advisor = Depends(get_current_advisor), db: Session = Depends(get_db)):
    threads.delete_thread(db, _user(db, advisor), thread_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{message_id}/rating", status_code=status.HTTP_204_NO_CONTENT)
def rate_message(message_id: int, body: RatingIn, advisor: Advisor = Depends(get_current_advisor),
                 db: Session = Depends(get_db)):
    threads.rate(db, _user(db, advisor), message_id, body.helpful)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{message_id}/flag", response_model=FlagOut, status_code=status.HTTP_201_CREATED)
def flag_message(message_id: int, body: FlagIn, advisor: Advisor = Depends(get_current_advisor),
                 db: Session = Depends(get_db)):
    return {"id": threads.flag(db, _user(db, advisor), message_id, body.issue)}
