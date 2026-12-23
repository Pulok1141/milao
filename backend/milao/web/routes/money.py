"""Where the money stands: today's summary, reconciling, the books and the monthly report."""

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from ... import history, insights, ledger, reports, service
from ...db import CaseRow, JournalRow, MatchRow, PaymentRow, RunRow
from ...matching import BENCHMARK_PATH
from ..deps import Analyst, Config, Db, Matcher, Viewer, slow_down

router = APIRouter(tags=["money"])
Month = Annotated[str, Query(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


def _run(r: RunRow) -> dict:
    return {
        "id": r.id,
        "as_of": r.as_of,
        "started_by": r.started_by,
        "seconds": r.seconds,
        "orders": r.orders,
        "payments": r.payments,
        "new_matches": r.new_matches,
        "opened": r.opened,
        "cleared": r.cleared,
    }


@router.get("/summary")
def summary(db: Db, settings: Config, person: Viewer):
    live = CaseRow.status.in_(("open", "pending"))
    by_kind = {
        kind: {"count": count, "amount": int(amount)}
        for kind, count, amount in db.execute(
            select(CaseRow.kind, func.count(), func.sum(CaseRow.amount))
            .where(live)
            .group_by(CaseRow.kind)
        )
    }
    accounts = ledger.balances(db)
    by_method = select(MatchRow.method, func.count()).group_by(MatchRow.method)
    last = db.scalars(select(RunRow).order_by(RunRow.id.desc()).limit(1)).first()
    return {
        "kinds": by_kind,
        "pending": db.scalar(
            select(func.count()).select_from(CaseRow).where(CaseRow.status == "pending")
        ),
        "providers": [
            {
                "code": code,
                "name": c.name,
                "owed": accounts.get(ledger.owed(code), 0),
                "claimed": accounts.get(ledger.claims(code), 0),
            }
            for code, c in settings.contracts.items()
        ],
        "banked": accounts.get(ledger.BANK, 0),
        "sales": -accounts.get(ledger.SALES, 0),
        "unexplained": -accounts.get(ledger.UNEXPLAINED, 0),
        "matches": dict(db.execute(by_method).all()),
        "payments": db.scalar(
            select(func.count()).select_from(PaymentRow).where(PaymentRow.kind == "payment")
        ),
        "last_run": _run(last) if last else None,
    }


@router.get("/insights")
def look_ahead(db: Db, settings: Config, person: Viewer):
    now = datetime.now(UTC)
    return {"daily": insights.daily(db, now), "expected": insights.expected(db, settings, now)}


@router.post("/runs")
def start_run(db: Db, settings: Config, model: Matcher, person: Analyst):
    slow_down(db, "run", person.email, 30, timedelta(minutes=5))
    record = service.run(db, settings, model, datetime.now(UTC), person.email)
    db.commit()
    return _run(record)


@router.get("/books")
def books(db: Db, person: Viewer):
    entries = db.scalars(select(JournalRow).order_by(JournalRow.seq.desc()).limit(40))
    return {
        "balances": ledger.balances(db),
        "entries": [
            {
                "seq": e.seq,
                "at": e.at,
                "memo": e.memo,
                "lines": e.lines,
                "posted_by": e.posted_by,
                "hash": e.hash,
            }
            for e in entries
        ],
    }


@router.get("/books/verify")
def verify_books(db: Db, person: Viewer):
    return ledger.verify(db)


@router.get("/report")
def report(db: Db, settings: Config, person: Viewer, month: Month):
    return reports.figures(db, settings, month)


@router.get("/report.xlsx")
def report_file(
    db: Db, settings: Config, person: Viewer, month: Month, lang: Literal["en", "bn"] = "en"
):
    from ... import excel  # slow to load, and only this download needs it

    data = excel.workbook(db, settings, month, lang)
    history.record(db, person.email, "exported", f"report {month}")
    db.commit()
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=milao-{month}.xlsx"},
    )


@router.get("/accuracy")
def accuracy(person: Viewer):
    return json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
