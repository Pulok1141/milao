"""Fills an empty database with an invented shop, so there is something to look at."""

from datetime import UTC, datetime

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from .config import Settings, SettingsError
from .db import Base, CaseRow, DepositRow, OrderRow, PaymentRow, SettlementRow, UserRow
from .matching.matcher import Model
from .security import hash_password
from .service import ENGINE, approve, decide, run
from .simulator import LIVE_SALE, simulate

DEMO_PASSWORD = "milao-demo"
KEEP = {"users", "sessions", "throttle"}  # starting over does not sign anyone out
DEMO_USERS = (
    ("nadia@demo.milao", "Nadia", "analyst"),
    ("karim@demo.milao", "Karim", "approver"),
    ("rahima@demo.milao", "Rahima", "owner"),
    ("guest@demo.milao", "Guest", "viewer"),
)


def refuse_to_mix(session: Session, settings: Settings) -> None:
    """The demo's password is public and its "start over" erases everything, so a demo
    and a real shop must never share a database."""
    people = set(session.scalars(select(UserRow.email)))
    from_demo = any(email in people for email, _, _ in DEMO_USERS)
    if from_demo and not settings.demo:
        raise SettingsError(
            "This database was made by the demo, and anyone can look up the demo's password. "
            "Give your real shop a new, empty database."
        )
    if people and not from_demo and settings.demo:
        raise SettingsError(
            "This database belongs to a real shop, and the demo would open it to strangers. "
            "Set MILAO_DEMO=0, or give the demo a database of its own."
        )


def add_demo_users(session: Session) -> None:
    known = set(session.scalars(select(UserRow.email)))
    missing = [person for person in DEMO_USERS if person[0] not in known]
    if missing:
        password = hash_password(DEMO_PASSWORD)  # one for all: the password is public anyway
        for email, name, role in missing:
            session.add(UserRow(email=email, name=name, role=role, password_hash=password))
        session.flush()


def reset(session: Session, settings: Settings, model: Model, orders: int = 3000) -> None:
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in KEEP:
            session.execute(delete(table))
    session.expunge_all()
    add_demo_users(session)
    now = datetime.now(UTC).replace(microsecond=0)
    snap, _ = simulate(settings.contracts, orders, 30, 2026, LIVE_SALE, now)
    for table, records in (
        (OrderRow, snap.orders),
        (PaymentRow, snap.payments),
        (SettlementRow, snap.settlements),
        (DepositRow, snap.deposits),
    ):
        names = list(records[0].__dataclass_fields__)
        session.execute(insert(table), [{n: getattr(r, n) for n in names} for r in records])
    run(session, settings, model, now, ENGINE)
    _some_decisions(session, settings)


def _some_decisions(session: Session, settings: Settings) -> None:
    """A morning's work, so the approval queue and the books are not empty."""
    analyst, approver = DEMO_USERS[0][0], DEMO_USERS[1][0]
    for kind, action, count in (
        ("payout_mismatch", "claim_from_provider", 3),
        ("fee_overcharge", "claim_from_provider", 2),
        ("not_settled", "claim_from_provider", 2),
        ("refund_missing", "refund_customer", 2),
        ("claimed_no_payment", "hold_order", 3),
    ):
        of_kind = select(CaseRow.id).where(CaseRow.kind == kind)
        largest = of_kind.order_by(CaseRow.amount.desc(), CaseRow.id).limit(count)
        for case_id in session.scalars(largest).all():
            case = decide(session, settings, case_id, action, "", "", analyst)
            if case.status == "pending" and kind != "claimed_no_payment":
                approve(session, case.id, approver)
