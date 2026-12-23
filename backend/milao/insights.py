"""What the records say about the days behind and the days ahead. Plain arithmetic."""

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings
from .db import CaseRow, DepositRow, PaymentRow, SettlementRow
from .domain import DHAKA, local_day
from .money import fee_for

DAYS_BACK = 30
DAYS_AHEAD = 7
ODD = 3.5  # robust z-score beyond which a day is worth a look (Iglewicz and Hoaglin)


def daily(session: Session, now: datetime, days: int = DAYS_BACK) -> list[dict]:
    """Money received per Dhaka day, with unusual days marked."""
    today = local_day(now)
    first = today - timedelta(days=days - 1)
    start = datetime(first.year, first.month, first.day, tzinfo=DHAKA)
    amounts: dict = defaultdict(int)
    counts: dict = defaultdict(int)
    query = select(PaymentRow.occurred_at, PaymentRow.amount).where(
        PaymentRow.kind == "payment", PaymentRow.occurred_at >= start
    )
    for at, amount in session.execute(query):
        day = local_day(at)
        amounts[day] += amount
        counts[day] += 1
    rows = [first + timedelta(days=i) for i in range(days)]
    odd = _odd_days([amounts[d] for d in rows[:-1]])  # today is not over yet
    return [
        {
            "day": d.isoformat(),
            "amount": amounts[d],
            "payments": counts[d],
            "odd": odd[i] if i < len(odd) else "",
        }
        for i, d in enumerate(rows)
    ]


def _odd_days(amounts: list[int]) -> list[str]:
    """Median and median deviation, so one huge day cannot hide another."""
    if sum(a > 0 for a in amounts) < 10:
        return [""] * len(amounts)
    middle = median(amounts)
    spread = median(abs(a - middle) for a in amounts)
    if not spread:
        return [""] * len(amounts)
    scores = [0.6745 * (a - middle) / spread for a in amounts]
    return ["high" if s > ODD else "low" if s < -ODD else "" for s in scores]


def expected(session: Session, settings: Settings, now: datetime) -> dict:
    """What providers should pay out, day by day, after their agreed fee.

    Money already overdue is counted from the open cases, so the figure always agrees with
    the list a person is sent to, and money already claimed back is not counted twice.
    """
    today = local_day(now)
    settled: dict = defaultdict(int)
    batches: dict = defaultdict(lambda: [0, today])
    columns = (
        SettlementRow.provider,
        SettlementRow.batch,
        SettlementRow.trx_id,
        SettlementRow.gross,
        SettlementRow.fee,
        SettlementRow.settled_on,
    )
    for provider, batch, trx_id, gross, fee, settled_on in session.execute(select(*columns)):
        settled[(provider, trx_id)] += gross
        batches[(provider, batch)][0] += gross - fee
        batches[(provider, batch)][1] = settled_on

    days = {today + timedelta(days=i): defaultdict(int) for i in range(DAYS_AHEAD)}
    later: dict = defaultdict(int)

    def add(due, provider: str, amount: int) -> None:
        if due >= today:
            days.get(due, later)[provider] += amount

    query = select(
        PaymentRow.provider, PaymentRow.trx_id, PaymentRow.amount, PaymentRow.occurred_at
    ).where(PaymentRow.kind == "payment")
    for provider, trx_id, amount, at in session.execute(query):
        contract = settings.contracts.get(provider)
        missing = amount - settled[(provider, trx_id)]
        if contract and missing > 0:
            due = local_day(at) + timedelta(days=contract.settle_days)
            add(due, provider, missing - fee_for(missing, contract.fee_bps))
    arrived = {tuple(r) for r in session.execute(select(DepositRow.provider, DepositRow.batch))}
    for (provider, batch), (net, settled_on) in batches.items():
        if (provider, batch) not in arrived and net > 0:
            add(settled_on + timedelta(days=1), provider, net)

    late = (
        select(CaseRow.provider, func.sum(CaseRow.amount))
        .where(CaseRow.kind == "not_settled", CaseRow.status.in_(("open", "pending")))
        .group_by(CaseRow.provider)
    )
    return {
        "days": [{"day": d.isoformat(), "providers": dict(p)} for d, p in days.items()],
        "late": {provider: int(amount) for provider, amount in session.execute(late)},
        "later": dict(later),
        "total": sum(sum(p.values()) for p in days.values()),
    }
