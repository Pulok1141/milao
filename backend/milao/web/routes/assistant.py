"""Ask Milao."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ...assistant import ask
from ...say import told
from ..deps import Config, Db, Viewer, slow_down

router = APIRouter(tags=["assistant"])


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    lang: Literal["en", "bn"] = "en"


@router.post("/ask")
def ask_milao(body: Question, request: Request, db: Db, settings: Config, person: Viewer):
    slow_down(db, "ask", person.email, 40, timedelta(minutes=5))
    answer = ask(
        db,
        settings,
        body.question,
        body.lang,
        person.role,
        datetime.now(UTC),
        request.app.state.talk,
    )
    return {
        "topic": answer.topic,
        "text": told(answer.text, body.lang),
        "rows": [
            {"name": told(r.name, body.lang), "amount": r.amount, "count": r.count, "href": r.href}
            for r in answer.rows
        ],
        "href": answer.href,
        "by": answer.by,
    }
