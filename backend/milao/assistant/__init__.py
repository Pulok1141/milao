"""Ask Milao a question in English, Bangla or Bangla typed in English letters.

The answer always comes from the shop's own records, worked out here, with no
outside service. If the owner has switched Claude on, it may choose the topic and
word the reply, but from a fact sheet that holds totals only, and every number in
its reply is checked against that sheet. A reply that fails the check is thrown
away and the plain answer is used. The assistant can look; it cannot decide.
"""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from ..config import Settings
from . import claude, topics
from .topics import Answer, Desk

__all__ = ["Answer", "ask"]


def ask(
    session: Session,
    settings: Settings,
    question: str,
    lang: str,
    role: str,
    now: datetime,
    talk: Callable | None = None,
) -> Answer:
    desk = Desk(session, settings, now, role)
    topic, subject = topics.understand(desk, question)
    answer = topics.answer(desk, topic, subject)
    # Questions about one order or case name something private, so they stay here.
    if not settings.ai or topic in ("case", "find"):
        return answer
    sheet = topics.fact_sheet(desk)
    session.commit()  # hold nothing in the database while waiting for a reply
    reply = claude.word(settings.ai_model, question, lang, sheet, talk)
    if reply is None:
        return answer
    if reply.topic not in (topic, "unknown"):
        answer = topics.answer(desk, reply.topic, "")
    answer.text, answer.by = reply.answer, "claude"
    return answer
