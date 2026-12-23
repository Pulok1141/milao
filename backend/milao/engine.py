"""Three-way reconciliation: the shop's orders, the provider's payments, the bank.

A pure function. It reads a snapshot and returns what matched and what does not
add up. It never touches the database, so it can be tested and benchmarked alone.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from .domain import CaseFound, Contract, MatchFound, Order, Payment, Snapshot, local_day
from .matching.matcher import Model, build_pairs, propose
from .matching.similarity import clean_trx, skeleton
from .money import fee_for

# How long to wait for late information before calling something a problem.
CLAIM_GRACE = timedelta(hours=2)
RECORD_GRACE = timedelta(hours=1)
ORPHAN_GRACE = timedelta(hours=24)
SETTLE_GRACE_DAYS = 1
DEPOSIT_GRACE_DAYS = 2
REVIEW_MIN_PROBABILITY = 0.2
MAX_SUGGESTIONS = 5
FULL_ID_LENGTH = 8  # shorter than this is a fragment, not a TrxID


@dataclass(slots=True)
class Result:
    matches: list[MatchFound]  # new ones only; pinned matches are not repeated
    cases: list[CaseFound]


def reconcile(
    snap: Snapshot,
    contracts: dict[str, Contract],
    model: Model,
    as_of: datetime,
    pinned: dict[str, tuple[str, str]] | None = None,
    by_person: frozenset[str] = frozenset(),
    forbidden: frozenset[tuple[str, str]] = frozenset(),
) -> Result:
    """`pinned` maps an order to the payment already agreed for it, and `by_person`
    names the orders where a person agreed it. `forbidden` holds (order, TrxID)
    pairs a person has ruled out."""
    orders = {o.ref: o for o in snap.orders}
    payments = {p.key: p for p in snap.payments if p.kind == "payment"}
    owner: dict[tuple[str, str], str] = {}  # payment -> order
    paid_by: dict[str, Payment] = {}  # order -> payment
    for ref, key in (pinned or {}).items():
        if ref in orders and key in payments:
            owner[key], paid_by[ref] = ref, payments[key]

    matches: list[MatchFound] = []
    cases: list[CaseFound] = []

    def accept(order: Order, payment: Payment, method: str, confidence: float) -> None:
        owner[payment.key], paid_by[order.ref] = order.ref, payment
        matches.append(
            MatchFound(order.ref, payment.provider, payment.trx_id, method, round(confidence, 6))
        )

    duplicates = _match_by_reference(orders, payments, owner, paid_by, accept, cases)
    in_review = _match_by_claim(
        orders, payments, owner, paid_by, accept, cases, model, by_person, forbidden, as_of
    )
    _check_matched_orders(orders, paid_by, snap, cases, as_of)

    for key, p in payments.items():
        explained = key in owner or key in duplicates or key in in_review
        if not explained and as_of - p.occurred_at > ORPHAN_GRACE:
            evidence = {"payment": describe_payment(p)}
            cases.append(CaseFound("orphan_payment", p.trx_id, p.provider, p.amount, evidence))

    _check_settlements(snap, payments, contracts, cases, as_of)

    matches.sort(key=lambda m: m.order_ref)
    cases.sort(key=lambda c: c.fingerprint)
    return Result(matches, cases)


def _match_by_reference(orders, payments, owner, paid_by, accept, cases) -> set:
    """Checkout payments carry the order number, so matching is certain."""
    by_order: dict[str, list[Payment]] = defaultdict(list)
    for p in payments.values():
        if p.order_ref in orders:
            by_order[p.order_ref].append(p)
    duplicates = set()
    for ref in sorted(by_order):
        order = orders[ref]
        for p in sorted(by_order[ref], key=lambda p: (p.occurred_at, p.trx_id)):
            if p.key in owner:
                continue
            if ref not in paid_by:
                accept(order, p, "reference", 1.0)
                continue
            duplicates.add(p.key)
            evidence = {
                "order": describe_order(order),
                "payment": describe_payment(paid_by[ref]),
                "second_payment": describe_payment(p),
            }
            cases.append(CaseFound("duplicate_charge", p.trx_id, p.provider, p.amount, evidence))
    return duplicates


def _match_by_claim(
    orders, payments, owner, paid_by, accept, cases, model, by_person, forbidden, as_of
) -> set:
    """Hand-typed claims. Accept only when sure; otherwise ask a person."""
    manual = [o for o in orders.values() if o.channel == "manual"]
    unreferenced = [p for p in payments.values() if not p.order_ref]

    # Orders matched by an earlier run still compete here. If they were left out,
    # each run would see less competition, grow more confident, and accept what the
    # run before it was unsure about. Only a person's answer removes a rival.
    settled = {paid_by[ref].key for ref in by_person if ref in paid_by}
    contenders = [o for o in manual if o.ref not in by_person]
    available = [p for p in unreferenced if p.key not in settled]
    pairs = build_pairs(contenders, available, forbidden, crowd=unreferenced)
    for proposal in propose(contenders, pairs, model):
        order, payment = proposal.order, proposal.payment
        if order.ref in paid_by or payment is None or payment.key in owner:
            continue
        if proposal.confidence >= model.threshold:
            accept(order, payment, "scored", proposal.confidence)

    # With the certain ones out of the way, look again at what is left. These
    # scores only rank suggestions for a person. Nothing is accepted from here.
    leftover = [o for o in manual if o.ref not in paid_by]
    free = [p for p in unreferenced if p.key not in owner]
    suggestions = propose(leftover, build_pairs(leftover, free, forbidden), model)

    owner_by_id = {(k[0], skeleton(k[1])): (k, ref) for k, ref in owner.items()}
    in_review: set = set()
    for proposal in suggestions:
        order = proposal.order
        typed = clean_trx(order.claimed_trx)
        taken = owner_by_id.get((order.provider, skeleton(typed))) if typed else None
        if taken:
            key, other_ref = taken
            evidence = {
                "order": describe_order(order),
                "payment": describe_payment(payments[key]),
                "other_order": describe_order(orders[other_ref]),
            }
            cases.append(CaseFound("trx_reused", order.ref, order.provider, order.amount, evidence))
            continue
        claims_payment = bool(typed) or order.status == "paid"
        options = [c for c in proposal.candidates if c[1] >= REVIEW_MIN_PROBABILITY]
        if not options and claims_payment and len(typed) < FULL_ID_LENGTH:
            # No usable TrxID, but unexplained money of the right size is nearby.
            # Calling this customer a cheat would be a guess.
            options = proposal.candidates
        if options:
            in_review.update(p.key for p, _ in options)
            evidence = {
                "order": describe_order(order),
                "candidates": [
                    describe_payment(p) | {"probability": round(prob, 4)}
                    for p, prob in options[:MAX_SUGGESTIONS]
                ],
                "other_candidates": max(0, len(options) - MAX_SUGGESTIONS),
            }
            cases.append(
                CaseFound("needs_review", order.ref, order.provider, order.amount, evidence)
            )
        elif claims_payment:
            _claim_without_payment(order, cases, as_of)

    for order in orders.values():
        if order.channel != "manual" and order.status == "paid" and order.ref not in paid_by:
            _claim_without_payment(order, cases, as_of)
    return in_review


def _claim_without_payment(order: Order, cases, as_of) -> None:
    if as_of - order.created_at > CLAIM_GRACE:
        evidence = {"order": describe_order(order)}
        cases.append(
            CaseFound("claimed_no_payment", order.ref, order.provider, order.amount, evidence)
        )


def _check_matched_orders(orders, paid_by, snap, cases, as_of) -> None:
    refunded_to_order: dict[str, int] = defaultdict(int)
    refunded_to_trx: dict[tuple, int] = defaultdict(int)
    for p in snap.payments:
        if p.kind == "refund":
            if p.order_ref:
                refunded_to_order[p.order_ref] += p.amount
            else:
                refunded_to_trx[(p.provider, p.original_trx)] += p.amount

    for ref, p in paid_by.items():
        order = orders[ref]
        evidence = {"order": describe_order(order), "payment": describe_payment(p)}
        if order.status == "unpaid" and as_of - p.occurred_at > RECORD_GRACE:
            cases.append(CaseFound("paid_not_recorded", ref, p.provider, p.amount, evidence))
        if p.amount != order.amount:
            gap = p.amount - order.amount
            cases.append(
                CaseFound(
                    "amount_mismatch", ref, p.provider, abs(gap), evidence | {"difference": gap}
                )
            )
        if order.refund_amount:
            sent = refunded_to_order[ref] + refunded_to_trx[p.key]
            if sent < order.refund_amount:
                cases.append(
                    CaseFound(
                        "refund_missing",
                        ref,
                        p.provider,
                        order.refund_amount - sent,
                        evidence | {"refund_promised": order.refund_amount, "refund_sent": sent},
                    )
                )


def _check_settlements(snap, payments, contracts, cases, as_of) -> None:
    today = local_day(as_of)
    settled: dict[tuple, int] = defaultdict(int)
    batches: dict[tuple, list] = defaultdict(list)
    for line in snap.settlements:
        settled[(line.provider, line.trx_id)] += line.gross
        batches[(line.provider, line.batch)].append(line)

    for key, p in payments.items():
        contract = contracts.get(p.provider)
        if not contract:
            continue
        due = local_day(p.occurred_at) + timedelta(days=contract.settle_days)
        missing = p.amount - settled[key]
        if missing > 0 and today > due + timedelta(days=SETTLE_GRACE_DAYS):
            evidence = {
                "payment": describe_payment(p),
                "due_on": due.isoformat(),
                "days_late": (today - due).days,
                "settled": settled[key],
            }
            cases.append(CaseFound("not_settled", p.trx_id, p.provider, missing, evidence))

    deposits = {(d.provider, d.batch): d for d in snap.deposits}
    for (provider, batch), lines in batches.items():
        net = sum(x.gross - x.fee for x in lines)
        settled_on = max(x.settled_on for x in lines)
        summary = {
            "batch": batch,
            "payments": len(lines),
            "gross": sum(x.gross for x in lines),
            "fee": sum(x.fee for x in lines),
            "net": net,
            "settled_on": settled_on.isoformat(),
        }
        contract = contracts.get(provider)
        if contract:
            agreed = {x.trx_id: fee_for(x.gross, contract.fee_bps) for x in lines if x.gross > 0}
            # Refund lines are left out: whether a fee is handed back varies by contract.
            over = [x for x in lines if x.gross > 0 and x.fee > agreed[x.trx_id]]
            if over:
                extra = sum(x.fee - agreed[x.trx_id] for x in over)
                evidence = {
                    "settlement": summary,
                    "agreed_fee_bps": contract.fee_bps,
                    "agreed_fee": sum(agreed.values()),
                    "overcharged_payments": len(over),
                    "examples": [
                        {
                            "trx_id": x.trx_id,
                            "gross": x.gross,
                            "fee": x.fee,
                            "agreed_fee": agreed[x.trx_id],
                        }
                        for x in sorted(over, key=lambda x: x.trx_id)[:5]
                    ],
                }
                cases.append(CaseFound("fee_overcharge", batch, provider, extra, evidence))

        deposit = deposits.get((provider, batch))
        if deposit is None and today <= settled_on + timedelta(days=DEPOSIT_GRACE_DAYS):
            continue
        received = deposit.amount if deposit else 0
        if received != net:
            evidence = {
                "settlement": summary,
                "deposit": {
                    "amount": received,
                    "deposited_on": deposit.deposited_on.isoformat() if deposit else None,
                },
                "difference": received - net,
            }
            cases.append(
                CaseFound("payout_mismatch", batch, provider, abs(received - net), evidence)
            )


def describe_order(o: Order) -> dict:
    return {
        "ref": o.ref,
        "amount": o.amount,
        "status": o.status,
        "channel": o.channel,
        "phone": o.customer_phone,
        "claimed_trx": o.claimed_trx,
        "at": o.created_at.isoformat(),
    }


def describe_payment(p: Payment) -> dict:
    return {
        "trx_id": p.trx_id,
        "amount": p.amount,
        "phone": p.payer_phone,
        "order_ref": p.order_ref,
        "at": p.occurred_at.isoformat(),
    }
