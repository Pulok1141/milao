"""Customer phone numbers: hidden by default, found on request, erased on request."""

import json
import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import vault
from .db import CaseRow, ForgottenRow, OrderRow, PaymentRow, exclusive
from .matching.similarity import clean_trx
from .money import ascii_digits

HIDDEN = "•"
_LONG_NUMBER = re.compile(r"\+?\d(?:[\s().-]*\d){6,}")


def clean_phone(value: str) -> str:
    """'+880 1712-345678' and '01712345678' are the same number."""
    digits = "".join(ch for ch in ascii_digits(value) if ch.isdigit())
    return digits[2:] if digits.startswith("880") else digits


def hide(phone: str) -> str:
    """01712345678 -> 017•••••678"""
    if len(phone) < 7:
        return HIDDEN * len(phone)
    return phone[:3] + HIDDEN * (len(phone) - 6) + phone[-3:]


def presentable(evidence: dict, reveal: bool = False) -> dict:
    """Evidence for the screen. Says whether phones agree before hiding them, since
    two hidden numbers can look the same."""
    asked = evidence.get("order", {}).get("phone", "")

    def walk(value):
        if isinstance(value, list):
            return [walk(v) for v in value]
        if not isinstance(value, dict):
            return value
        shown = {k: walk(v) for k, v in value.items()}
        if "phone" in value:
            shown["same_phone"] = bool(asked) and value["phone"] == asked
            shown["phone"] = value["phone"] if reveal else hide(value["phone"])
        return shown

    return walk(evidence)


def find(session: Session, phone: str) -> dict:
    """Everything held about one customer, to answer "what do you know about me?"."""
    orders = [o for o in session.scalars(select(OrderRow)) if o.customer_phone == phone]
    payments = [p for p in session.scalars(select(PaymentRow)) if p.payer_phone == phone]
    return {
        "orders": [{"ref": o.ref, "amount": o.amount, "at": o.created_at} for o in orders],
        "payments": [{"ref": p.trx_id, "amount": p.amount, "at": p.occurred_at} for p in payments],
        "cases": [c.id for c in _cases_about(session, phone)],
    }


def _cases_about(session: Session, phone: str) -> list[CaseRow]:
    return [
        c
        for c in session.scalars(select(CaseRow).order_by(CaseRow.id))
        if f'"{phone}"' in json.dumps(c.evidence) or phone in clean_phone(c.note)
    ]


def forget(session: Session, phone: str) -> dict:
    """Erase a number everywhere. The money stays in the books; the person does not.

    A keyed fingerprint is kept, so importing the same file again does not bring
    the number back.
    """
    exclusive(session, "run")
    counts = {"orders": 0, "payments": 0, "cases": 0}
    for order in session.scalars(select(OrderRow)):
        if order.customer_phone == phone:
            order.customer_phone = ""
            counts["orders"] += 1
    for payment in session.scalars(select(PaymentRow)):
        if payment.payer_phone == phone:
            payment.payer_phone = ""
            counts["payments"] += 1
    for case in _cases_about(session, phone):
        case.evidence = json.loads(json.dumps(case.evidence).replace(f'"{phone}"', '""'))
        if phone in clean_phone(case.note):
            # The number may be typed with spaces, so the whole note goes.
            case.note = ""
        counts["cases"] += 1
    fingerprint = vault().fingerprint(phone, "forgotten")[0]
    if not session.get(ForgottenRow, fingerprint):
        session.add(ForgottenRow(fingerprint=fingerprint, at=datetime.now(UTC)))
    session.flush()
    return counts


def drop_forgotten(session: Session, rows: list[dict]) -> None:
    """Blank the numbers of people who asked to be forgotten, before rows are stored."""
    forgotten = set(session.scalars(select(ForgottenRow.fingerprint)))
    if not forgotten:
        return
    for row in rows:
        for column in ("customer_phone", "payer_phone"):
            phone = row.get(column)
            if phone and forgotten.intersection(vault().fingerprint(phone, "forgotten")):
                row[column] = ""


def scrub(text: str) -> str:
    """Take out anything that could be a phone number, TrxID or email address."""
    words = []
    for word in _LONG_NUMBER.sub("[hidden]", ascii_digits(text)).split():
        plain = clean_trx(word)
        mixed = len(plain) >= 6 and any(c.isdigit() for c in plain) and not plain.isdigit()
        words.append("[hidden]" if mixed or "@" in word else word)
    return " ".join(words)
