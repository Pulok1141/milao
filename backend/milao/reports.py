"""The month in figures, for an accountant or the owner."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import history, ledger
from .config import Settings
from .db import CaseRow, PaymentRow, SettlementRow
from .domain import DHAKA
from .words import KINDS


def month_bounds(month: str) -> tuple[date, date]:
    """'2026-12' -> the first day of that month and the first day of the next."""
    first = date.fromisoformat(f"{month}-01")
    return first, (first + timedelta(days=32)).replace(day=1)


def start_of(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=DHAKA)


def figures(session: Session, settings: Settings, month: str) -> dict:
    """The numbers in the report. The web page prints the same ones."""
    first, after = month_bounds(month)
    within = (PaymentRow.occurred_at >= start_of(first), PaymentRow.occurred_at < start_of(after))
    providers = {
        code: {"name": c.name, "received": 0, "payments": 0, "refunded": 0, "fee": 0, "paid_out": 0}
        for code, c in settings.contracts.items()
    }
    for code, kind, amount, count in session.execute(
        select(PaymentRow.provider, PaymentRow.kind, func.sum(PaymentRow.amount), func.count())
        .where(*within)
        .group_by(PaymentRow.provider, PaymentRow.kind)
    ):
        if code in providers:
            row = providers[code]
            row["received" if kind == "payment" else "refunded"] = int(amount)
            if kind == "payment":
                row["payments"] = count
    for code, gross, fee in session.execute(
        select(SettlementRow.provider, func.sum(SettlementRow.gross), func.sum(SettlementRow.fee))
        .where(SettlementRow.settled_on >= first, SettlementRow.settled_on < after)
        .group_by(SettlementRow.provider)
    ):
        if code in providers:
            providers[code]["fee"] = int(fee)
            providers[code]["paid_out"] = int(gross - fee)

    opened = (CaseRow.opened_at >= start_of(first), CaseRow.opened_at < start_of(after))
    problems: dict[str, dict] = {}
    for kind, status, count, amount in session.execute(
        select(CaseRow.kind, CaseRow.status, func.count(), func.sum(CaseRow.amount))
        .where(*opened)
        .group_by(CaseRow.kind, CaseRow.status)
    ):
        row = problems.setdefault(kind, {"found": 0, "amount": 0, "open": 0, "open_amount": 0})
        row["found"] += count
        row["amount"] += int(amount)
        if status in ("open", "pending"):
            row["open"] += count
            row["open_amount"] += int(amount)
    return {
        "month": month,
        "made_at": datetime.now(UTC),
        "providers": providers,
        "problems": {kind: problems[kind] for kind in KINDS if kind in problems},
        "balances": ledger.balances(session),
        "books": ledger.verify(session),
        "history": history.verify(session),
    }
