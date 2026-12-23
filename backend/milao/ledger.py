"""Double-entry books that cannot be quietly edited. See chain.py for how."""

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import chain
from .db import JournalRow, exclusive

# Accounts. "owed" and "claims" are kept per provider, as "owed:nodipay".
BANK = "bank"
FEES = "fees"
SALES = "sales"
REFUNDS = "refunds"
REFUNDS_DUE = "refunds_due"
UNEXPLAINED = "unexplained"  # money received that no order accounts for yet


def owed(provider: str) -> str:
    return f"owed:{provider}"


def claims(provider: str) -> str:
    return f"claims:{provider}"


def _hash(row: JournalRow) -> str:
    return chain.digest(
        [
            row.seq,
            row.at.astimezone(UTC).isoformat(),
            row.source,
            row.memo,
            sorted(row.lines.items()),
            row.posted_by,
            row.prev_hash,
        ]
    )


def post(
    session: Session, source: str, memo: str, lines: dict[str, int], who: str
) -> JournalRow | None:
    """Add one balanced entry. `source` is unique, so nothing can be booked twice."""
    lines = {account: amount for account, amount in lines.items() if amount}
    if not lines:
        return None
    if sum(lines.values()) != 0:
        raise ValueError(f"entry does not balance: {lines}")
    exclusive(session, "journal")
    row = JournalRow(at=datetime.now(UTC), source=source, memo=memo, lines=lines, posted_by=who)
    chain.add(session, row, _hash)
    return row


def reverse(session: Session, source: str, new_source: str, memo: str, who: str) -> None:
    """Undo an entry by posting its mirror image. Nothing is ever deleted."""
    original = session.scalars(select(JournalRow).where(JournalRow.source == source)).first()
    if original:
        mirrored = {account: -amount for account, amount in original.lines.items()}
        post(session, new_source, memo, mirrored, who)


def balances(session: Session) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for lines in session.scalars(select(JournalRow.lines)):
        for account, amount in lines.items():
            totals[account] += amount
    return dict(totals)


def verify(session: Session) -> dict:
    return chain.verify(
        session, JournalRow, _hash, lambda row: "unbalanced" if sum(row.lines.values()) else None
    )
