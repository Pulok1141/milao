"""Who did what, and when. Never holds customer data, and never an IP address."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import chain
from .db import HistoryRow, exclusive

ACTIONS = (
    "signed_in", "signed_out", "sign_in_blocked", "password_changed", "two_step_on",
    "two_step_off", "recovery_used", "device_signed_out", "person_added", "role_changed",
    "person_stopped", "person_restored", "password_reset", "reconciled", "imported", "decided",
    "proposed", "approved", "sent_back", "phone_seen", "exported", "customer_found",
    "customer_forgotten", "demo_restarted",
)  # fmt: skip


def _hash(row: HistoryRow) -> str:
    return chain.digest(
        [
            row.seq,
            row.at.astimezone(UTC).isoformat(),
            row.who,
            row.action,
            row.subject,
            sorted(row.detail.items()),
            row.prev_hash,
        ]
    )


def record(session: Session, who: str, action: str, subject: str = "", **detail) -> None:
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    exclusive(session, "history")
    row = HistoryRow(
        at=datetime.now(UTC), who=who, action=action, subject=str(subject)[:200], detail=detail
    )
    chain.add(session, row, _hash)


def verify(session: Session) -> dict:
    return chain.verify(session, HistoryRow, _hash)


def latest(session: Session, who: str = "", action: str = "", before: int = 0, limit: int = 50):
    query = select(HistoryRow).order_by(HistoryRow.seq.desc()).limit(limit)
    if who:
        query = query.where(HistoryRow.who == who)
    if action:
        query = query.where(HistoryRow.action == action)
    if before:
        query = query.where(HistoryRow.seq < before)
    return session.scalars(query).all()
