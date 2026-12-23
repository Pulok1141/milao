"""Why does Milao think this payment belongs to this order?

The matching model is linear in log-odds, so its score splits exactly into one
part per clue. Each part is measured against an ordinary pair of strangers (the
average wrong pair in training) who typed no TrxID. That is what makes "the phone
matches" count for something, "they paid within a day" count for little, and a TrxID
nobody typed count for nothing. With a linear model these are the Shapley values,
not an approximation of them.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import PaymentRow
from .domain import Order, Payment
from .matching.matcher import AFTER, BEFORE, FEATURES, Model, features_for

# Several model features can describe one clue a person would recognise.
CLUES = {
    "trx_id": ("id_exact", "id_similarity", "id_missing"),
    "amount": ("amount_exact", "amount_gap"),
    "phone": ("phone_match",),
    "time": ("hours_apart",),
    "crowd": ("amount_crowding",),
}


def stranger(model: Model) -> list[float]:
    """An ordinary wrong pair, where the customer typed no TrxID."""
    silent = {"id_exact": 0.0, "id_similarity": 0.0, "id_missing": 1.0}
    usual = dict(zip(FEATURES, model.meta["stranger"], strict=True))
    return list((usual | silent).values())


def clues(model: Model, features: list[float]) -> dict[str, float]:
    """Points for and against, in log-odds. They add up to the score minus a stranger's."""
    part = {
        name: weight * (value - usual)
        for name, weight, value, usual in zip(
            FEATURES, model.weights, features, stranger(model), strict=True
        )
    }
    return {clue: round(sum(part[name] for name in names), 3) for clue, names in CLUES.items()}


def explain_candidates(session: Session, model: Model, provider: str, evidence: dict) -> dict:
    """TrxID -> clues, for every suggested payment in a "needs review" case."""
    slip = evidence["order"]
    order = Order(
        slip["ref"],
        provider,
        slip["channel"],
        slip["amount"],
        slip["status"],
        datetime.fromisoformat(slip["at"]),
        slip["phone"],
        slip["claimed_trx"],
    )
    crowding = _same_amount_nearby(session, order, BEFORE, AFTER)
    found = {}
    for c in evidence["candidates"]:
        payment = Payment(
            provider,
            c["trx_id"],
            "payment",
            c["amount"],
            datetime.fromisoformat(c["at"]),
            c["phone"],
        )
        found[c["trx_id"]] = clues(model, features_for(order, payment, crowding))
    return found


def _same_amount_nearby(session: Session, order: Order, before: timedelta, after: timedelta) -> int:
    return session.scalar(
        select(func.count())
        .select_from(PaymentRow)
        .where(
            PaymentRow.provider == order.provider,
            PaymentRow.kind == "payment",
            PaymentRow.order_ref == "",
            PaymentRow.amount == order.amount,
            PaymentRow.occurred_at.between(order.created_at - before, order.created_at + after),
        )
    )
