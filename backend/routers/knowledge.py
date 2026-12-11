"""GET /api/v1/knowledge/passages/{chunk_id} (spec 40): a cited passage for the AI answer's source panel. Any signed-in
role; only live passages whose audience fits the caller (404 otherwise, and the panel shows the saved quote)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.deps import get_current_user
from core.errors import not_found
from database import get_db
from models import User
from schemas.knowledge import PassageDetailOut
from services.knowledge.search import passage_for

router = APIRouter(prefix="/api/v1/knowledge", tags=["Knowledge base"])


@router.get("/passages/{chunk_id}", response_model=PassageDetailOut)
def get_passage(chunk_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    passage = passage_for(db, chunk_id, user.role)
    if passage is None:
        raise not_found("Passage")
    return passage
