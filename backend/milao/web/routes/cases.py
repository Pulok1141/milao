"""The list of problems, one problem in full, and decisions about it."""

import csv
import io
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from ... import history, messages, service
from ...db import CaseRow
from ...explain import explain_candidates
from ...privacy import presentable
from ...say import Say, safe
from ..deps import Analyst, Approver, Config, Db, Matcher, Viewer

router = APIRouter(tags=["cases"])
PAGE_SIZE = 50


class Decision(BaseModel):
    action: str = Field(max_length=30)
    note: str = Field("", max_length=900)
    trx_id: str = Field("", max_length=60)


def _filtered(kind: str, status: str, provider: str, q: str):
    query = select(CaseRow)
    if kind:
        query = query.where(CaseRow.kind == kind)
    if status == "closed":
        query = query.where(CaseRow.status.in_(("resolved", "cleared", "recovered")))
    elif status:
        query = query.where(CaseRow.status == status)
    if provider:
        query = query.where(CaseRow.provider == provider)
    if q := q.strip():
        number = int(q) if q.isascii() and q.isdigit() and len(q) < 10 else -1
        query = query.where(
            or_(CaseRow.subject.icontains(q, autoescape=True), CaseRow.id == number)
        )
    return query


def _brief(c: CaseRow) -> dict:
    return {
        "id": c.id,
        "kind": c.kind,
        "subject": c.subject,
        "provider": c.provider,
        "amount": c.amount,
        "status": c.status,
        "opened_at": c.opened_at,
        "action": c.action,
    }


def _full(db, settings, model, c: CaseRow, reveal: bool = False) -> dict:
    evidence = presentable(c.evidence, reveal)
    if "candidates" in evidence:
        why = explain_candidates(db, model, c.provider, c.evidence)
        for candidate in evidence["candidates"]:
            candidate["why"] = why[candidate["trx_id"]]
    contract = settings.contracts.get(c.provider)
    return _brief(c) | {
        "evidence": evidence,
        "action_trx": c.action_trx,
        "note": c.note,
        "proposed_by": c.proposed_by,
        "decided_by": c.decided_by,
        "closed_at": c.closed_at,
        "message": messages.draft(c, contract.name if contract else c.provider),
    }


@router.get("/cases")
def list_cases(
    db: Db,
    person: Viewer,
    kind: str = "",
    status: str = "open",
    provider: str = "",
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
):
    query = _filtered(kind, status, provider, q)
    total, amount = db.execute(
        query.with_only_columns(func.count(), func.coalesce(func.sum(CaseRow.amount), 0))
    ).one()
    rows = db.scalars(
        query.order_by(CaseRow.amount.desc(), CaseRow.id)
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    return {
        "total": total,
        "amount": int(amount),
        "page_size": PAGE_SIZE,
        "cases": [_brief(c) for c in rows],
    }


@router.get("/cases/export.csv")
def export_cases(
    db: Db,
    person: Viewer,
    kind: str = "",
    status: str = "open",
    provider: str = "",
    q: Annotated[str, Query(max_length=100)] = "",
):
    """A list to send to a provider or an accountant."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["case", "problem", "about", "provider", "taka", "status", "opened"])
    count = 0
    for c in db.scalars(_filtered(kind, status, provider, q).order_by(CaseRow.id)):
        taka = f"{c.amount // 100}.{c.amount % 100:02d}"
        row = [c.id, c.kind, c.subject, c.provider, taka, c.status, c.opened_at.date()]
        writer.writerow([safe(v) for v in row])
        count += 1
    history.record(db, person.email, "exported", "cases", rows=count)
    db.commit()
    return PlainTextResponse(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=milao-cases.csv"},
    )


@router.get("/cases/{case_id}")
def one_case(case_id: int, db: Db, settings: Config, model: Matcher, person: Viewer):
    return _full(db, settings, model, _find(db, case_id))


@router.post("/cases/{case_id}/reveal")
def reveal(case_id: int, db: Db, settings: Config, model: Matcher, person: Analyst):
    """Show the customer's phone number, and remember who asked."""
    case = _find(db, case_id)
    history.record(db, person.email, "phone_seen", case.id)
    db.commit()
    return _full(db, settings, model, case, reveal=True)


@router.post("/cases/{case_id}/decide")
def decide(case_id: int, body: Decision, db: Db, settings: Config, model: Matcher, person: Analyst):
    case = service.decide(db, settings, case_id, body.action, body.note, body.trx_id, person.email)
    db.commit()
    return _full(db, settings, model, case)


@router.post("/cases/{case_id}/approve")
def approve(case_id: int, db: Db, settings: Config, model: Matcher, person: Approver):
    case = service.approve(db, case_id, person.email)
    db.commit()
    return _full(db, settings, model, case)


@router.post("/cases/{case_id}/send-back")
def send_back(case_id: int, db: Db, settings: Config, model: Matcher, person: Approver):
    case = service.send_back(db, case_id, person.email)
    db.commit()
    return _full(db, settings, model, case)


def _find(db, case_id: int) -> CaseRow:
    case = db.get(CaseRow, case_id)
    if not case:
        raise HTTPException(404, Say("There is no such case.", "এমন কোনো কেস নেই।"))
    return case
