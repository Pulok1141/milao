"""Runs a reconciliation against the database, and carries out decisions on cases."""

import time
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from . import history, ledger
from .config import Settings
from .db import (
    CaseRow,
    DepositRow,
    MatchRow,
    OrderRow,
    PaymentRow,
    RejectionRow,
    RunRow,
    SettlementRow,
    exclusive,
)
from .domain import Deposit, Order, Payment, SettlementLine, Snapshot
from .engine import reconcile
from .matching.matcher import Model
from .say import Say

ENGINE = "Milao"

# What a person may decide for each kind of case. "dismiss" is always allowed.
ACTIONS: dict[str, tuple[str, ...]] = {
    "needs_review": ("match", "none_of_these"),
    "paid_not_recorded": ("release_order",),
    "claimed_no_payment": ("hold_order",),
    "trx_reused": ("hold_order",),
    "duplicate_charge": ("refund_customer",),
    "amount_mismatch": ("accept_difference", "settle_with_customer"),
    "fee_overcharge": ("claim_from_provider",),
    "not_settled": ("claim_from_provider",),
    "payout_mismatch": ("claim_from_provider",),
    "refund_missing": ("refund_customer",),
    "orphan_payment": ("refund_customer",),
}


class DecisionError(Exception):
    """The decision is not possible. The message is written for the person deciding."""


NOT_WAITING = Say("This case is not waiting for approval.", "এই কেস অনুমোদনের অপেক্ষায় নেই।")


def load_snapshot(session: Session) -> Snapshot:
    def rows(table, record):
        columns = [getattr(table, name) for name in record.__dataclass_fields__]
        return [record(*row) for row in session.execute(select(*columns))]

    return Snapshot(
        rows(OrderRow, Order),
        rows(PaymentRow, Payment),
        rows(SettlementRow, SettlementLine),
        rows(DepositRow, Deposit),
    )


def run(session: Session, settings: Settings, model: Model, as_of: datetime, who: str) -> RunRow:
    """Reconcile everything. Running it twice changes nothing the second time."""
    exclusive(session, "run")
    began = time.perf_counter()
    snap = load_snapshot(session)
    pinned, by_person = {}, set()
    for m in session.scalars(select(MatchRow)):
        pinned[m.order_ref] = (m.provider, m.trx_id)
        if m.method == "human":
            by_person.add(m.order_ref)
    forbidden = frozenset(
        (ref, trx)
        for ref, trx in session.execute(select(RejectionRow.order_ref, RejectionRow.trx_id))
    )
    result = reconcile(
        snap, settings.contracts, model, as_of, pinned, frozenset(by_person), forbidden
    )

    record = RunRow(
        as_of=as_of,
        started_by=who,
        seconds=0,
        orders=len(snap.orders),
        payments=len(snap.payments),
        new_matches=len(result.matches),
        opened=0,
        cleared=0,
    )
    session.add(record)
    session.flush()

    if result.matches:
        now = datetime.now(UTC)
        session.execute(
            insert(MatchRow),
            [
                {
                    "order_ref": m.order_ref,
                    "provider": m.provider,
                    "trx_id": m.trx_id,
                    "method": m.method,
                    "confidence": m.confidence,
                    "decided_by": ENGINE,
                    "decided_at": now,
                }
                for m in result.matches
            ],
        )
    _book(session, record.id, snap, result.matches)
    record.opened, record.cleared = _update_cases(session, result.cases, as_of)
    record.seconds = round(time.perf_counter() - began, 3)
    history.record(
        session,
        who,
        "reconciled",
        matched=record.new_matches,
        opened=record.opened,
        cleared=record.cleared,
    )
    return record


def _book(session: Session, run_id: int, snap: Snapshot, matches) -> None:
    """Move new money through the accounts: received, explained, then banked."""
    unbooked = {
        tuple(row)
        for row in session.execute(
            select(PaymentRow.provider, PaymentRow.trx_id).where(PaymentRow.booked.is_(False))
        )
    }
    received, sold, banked = defaultdict(int), defaultdict(int), defaultdict(int)
    amounts = {}
    for p in snap.payments:
        amounts[p.key] = p.amount
        if p.key not in unbooked:
            continue
        if p.kind == "payment":
            received[ledger.owed(p.provider)] += p.amount
            received[ledger.UNEXPLAINED] -= p.amount
        else:
            received[ledger.REFUNDS] += p.amount
            received[ledger.owed(p.provider)] -= p.amount
    for m in matches:
        amount = amounts[(m.provider, m.trx_id)]
        sold[ledger.UNEXPLAINED] += amount
        sold[ledger.SALES] -= amount

    fees: dict[tuple, int] = defaultdict(int)
    for line in snap.settlements:
        fees[(line.provider, line.batch)] += line.fee
    waiting = {
        tuple(row)
        for row in session.execute(
            select(DepositRow.provider, DepositRow.batch).where(DepositRow.booked.is_(False))
        )
    }
    ready = [d for d in snap.deposits if (d.provider, d.batch) in waiting & fees.keys()]
    for d in ready:
        fee = fees[(d.provider, d.batch)]
        banked[ledger.BANK] += d.amount
        banked[ledger.FEES] += fee
        banked[ledger.owed(d.provider)] -= d.amount + fee

    source = f"run:{run_id}"
    ledger.post(session, f"{source}:received", "Payments and refunds reported", received, ENGINE)
    ledger.post(session, f"{source}:sold", "Payments matched to orders", sold, ENGINE)
    ledger.post(session, f"{source}:banked", "Provider payouts banked", banked, ENGINE)
    session.execute(
        update(PaymentRow).where(PaymentRow.booked.is_(False)).values(booked=True),
        execution_options={"synchronize_session": False},
    )
    for d in ready:
        session.execute(
            update(DepositRow)
            .where(DepositRow.provider == d.provider, DepositRow.batch == d.batch)
            .values(booked=True),
            execution_options={"synchronize_session": False},
        )


def _update_cases(session: Session, found, as_of: datetime) -> tuple[int, int]:
    known = {c.fingerprint: c for c in session.scalars(select(CaseRow))}
    raised = {c.fingerprint: c for c in found}
    opened = cleared = 0
    for fingerprint, case in raised.items():
        row = known.get(fingerprint)
        if row is None:
            session.add(
                CaseRow(
                    fingerprint=fingerprint,
                    kind=case.kind,
                    subject=case.subject,
                    provider=case.provider,
                    amount=case.amount,
                    evidence=case.evidence,
                    opened_at=as_of,
                )
            )
            opened += 1
        elif row.status == "open":
            row.amount, row.evidence = case.amount, case.evidence
        elif row.status in ("cleared", "recovered") or row.action == "none_of_these":
            # The problem is back, or there are new suggestions to look at.
            row.status, row.amount, row.evidence = "open", case.amount, case.evidence
            row.action = row.action_trx = row.note = row.proposed_by = row.decided_by = ""
            row.closed_at = None
            opened += 1
    for fingerprint, row in known.items():
        if fingerprint in raised:
            continue
        if row.status in ("open", "pending"):
            row.status, row.closed_at, row.decided_by = "cleared", as_of, ENGINE
            cleared += 1
        elif row.status == "resolved" and row.action == "claim_from_provider":
            # The provider paid after all, so the claim against them is withdrawn.
            count = _claim_count(session, row)
            ledger.reverse(
                session,
                f"case:{row.id}:claim:{count}",
                f"case:{row.id}:recovered:{count}",
                f"{row.subject}: provider paid, claim withdrawn",
                ENGINE,
            )
            row.status = "recovered"
            cleared += 1
    return opened, cleared


def _claim_count(session: Session, case: CaseRow) -> int:
    prefix = f"case:{case.id}:claim:"
    return len(
        session.scalars(
            select(ledger.JournalRow.seq).where(ledger.JournalRow.source.startswith(prefix))
        ).all()
    )


def decide(
    session: Session,
    settings: Settings,
    case_id: int,
    action: str,
    note: str,
    trx_id: str,
    who: str,
) -> CaseRow:
    """Carry out a decision, or park it for a second person if the amount is large."""
    case = _locked(session, case_id)
    if case.status != "open":
        raise DecisionError(
            Say(f"This case is already {case.status}.", "এই কেসে আগেই সিদ্ধান্ত হয়ে গেছে।")
        )
    if action != "dismiss" and action not in ACTIONS[case.kind]:
        raise DecisionError(
            Say(
                "That decision does not apply to this kind of case.",
                "এই ধরনের কেসে এই সিদ্ধান্ত নেওয়া যায় না।",
            )
        )
    if action == "dismiss" and not note.strip():
        raise DecisionError(
            Say("Write a note saying why this can be dismissed.", "কেন বাদ দিচ্ছেন, সেটা লিখুন।")
        )
    if action == "match":
        if not trx_id:
            raise DecisionError(
                Say(
                    "Choose which payment belongs to this order.",
                    "এই অর্ডারের পেমেন্ট কোনটি, বেছে নিন।",
                )
            )
        if trx_id not in {c["trx_id"] for c in case.evidence["candidates"]}:
            raise DecisionError(
                Say(
                    "That payment is not one of the suggestions for this order.",
                    "এই পেমেন্ট এই অর্ডারের প্রস্তাবগুলোর মধ্যে নেই।",
                )
            )
    if action == "claim_from_provider" and case.evidence.get("difference", -1) > 0:
        raise DecisionError(
            Say(
                "The provider paid too much here, so there is nothing to claim.",
                "প্রোভাইডার এখানে বেশি টাকা দিয়েছে, তাই দাবি করার কিছু নেই।",
            )
        )

    case.action, case.note, case.action_trx = action, note.strip(), trx_id
    case.proposed_by = who
    if case.amount > settings.approval_limit:
        case.status = "pending"
        history.record(session, who, "proposed", case.id, kind=case.kind, decision=action)
    else:
        _carry_out(session, case, who)
        history.record(session, who, "decided", case.id, kind=case.kind, decision=action)
    return case


def approve(session: Session, case_id: int, who: str) -> CaseRow:
    case = _locked(session, case_id)
    if case.status != "pending":
        raise DecisionError(NOT_WAITING)
    if case.proposed_by == who:
        raise DecisionError(
            Say(
                "You proposed this, so someone else has to approve it.",
                "প্রস্তাবটি আপনার, তাই অনুমোদন অন্য কাউকে দিতে হবে।",
            )
        )
    _carry_out(session, case, who)
    history.record(session, who, "approved", case.id, kind=case.kind, decision=case.action)
    return case


def send_back(session: Session, case_id: int, who: str) -> CaseRow:
    case = _locked(session, case_id)
    if case.status != "pending":
        raise DecisionError(NOT_WAITING)
    history.record(session, who, "sent_back", case.id, kind=case.kind, decision=case.action)
    case.status = "open"
    case.action = case.action_trx = case.proposed_by = ""
    case.note = f"Sent back by {who}. {case.note}".strip()[:1000]
    return case


def _locked(session: Session, case_id: int) -> CaseRow:
    # Taken in the same order as a run takes it, so the two can never deadlock.
    exclusive(session, "run")
    case = session.get(CaseRow, case_id, with_for_update=True)
    if case is None:
        raise DecisionError(Say("There is no such case.", "এমন কোনো কেস নেই।"))
    return case


def _carry_out(session: Session, case: CaseRow, who: str) -> None:
    kind, action, amount, provider = case.kind, case.action, case.amount, case.provider
    lines: dict[str, int] = {}
    source = f"case:{case.id}:{action}"

    if action == "match":
        taken = session.scalars(
            select(MatchRow).where(
                (MatchRow.order_ref == case.subject)
                | ((MatchRow.provider == provider) & (MatchRow.trx_id == case.action_trx))
            )
        ).first()
        if taken:
            raise DecisionError(
                Say(
                    f"{taken.trx_id} was already matched to {taken.order_ref}. "
                    "Reconcile again to refresh this case.",
                    f"{taken.trx_id} আগেই {taken.order_ref} অর্ডারের সাথে মেলানো হয়েছে। "
                    "কেসটি হালনাগাদ করতে আবার হিসাব মেলান।",
                )
            )
        payment = session.get(PaymentRow, (provider, case.action_trx))
        session.add(
            MatchRow(
                order_ref=case.subject,
                provider=provider,
                trx_id=payment.trx_id,
                method="human",
                confidence=1.0,
                decided_by=who,
                decided_at=datetime.now(UTC),
            )
        )
        lines = {ledger.UNEXPLAINED: payment.amount, ledger.SALES: -payment.amount}
    elif action == "none_of_these":
        for candidate in case.evidence["candidates"]:
            session.merge(RejectionRow(order_ref=case.subject, trx_id=candidate["trx_id"]))
    elif action == "refund_customer":
        # Unmatched money goes back out of "unexplained"; a refund already
        # promised on a real sale reduces income instead.
        account = ledger.REFUNDS if kind == "refund_missing" else ledger.UNEXPLAINED
        lines = {account: amount, ledger.REFUNDS_DUE: -amount}
    elif action == "claim_from_provider":
        source = f"case:{case.id}:claim:{_claim_count(session, case) + 1}"
        account = ledger.FEES if kind == "fee_overcharge" else ledger.owed(provider)
        lines = {ledger.claims(provider): amount, account: -amount}

    ledger.post(session, source, f"{case.subject}: {action.replace('_', ' ')}", lines, who)
    case.status, case.decided_by, case.closed_at = "resolved", who, datetime.now(UTC)
