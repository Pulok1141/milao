"""Tamper-evident lists: every row stores the hash of the row before it.

Changing, removing or reordering any past row breaks every hash after it, and
`verify` says where. Someone who can rewrite the whole table could recompute the
chain, so each check also returns the latest hash: keep a copy of it elsewhere
(the monthly report prints it) and that gap is closed as well.
"""

import hashlib
import json
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

GENESIS = "0" * 64


def digest(body: list) -> str:
    return hashlib.sha256(json.dumps(body, separators=(",", ":")).encode()).hexdigest()


def add(session: Session, row, hash_of: Callable) -> None:
    """Link `row` to the end of its table. The caller holds the table's lock."""
    table = type(row)
    last = session.scalars(select(table).order_by(table.seq.desc()).limit(1)).first()
    row.seq = last.seq + 1 if last else 1
    row.prev_hash = last.hash if last else GENESIS
    row.hash = hash_of(row)
    session.add(row)
    session.flush()


def verify(session: Session, table, hash_of: Callable, extra: Callable | None = None) -> dict:
    """Recompute the whole chain. Reports the first row that does not fit."""
    previous, count = GENESIS, 0
    for row in session.scalars(select(table).order_by(table.seq)):
        count += 1
        problem = None
        if row.seq != count:
            problem = "missing"
        elif row.prev_hash != previous:
            problem = "out_of_order"
        elif hash_of(row) != row.hash:
            problem = "changed"
        elif extra:
            problem = extra(row)
        if problem:
            broken_at = count if problem == "missing" else row.seq
            return {"ok": False, "entries": count, "broken_at": broken_at, "problem": problem}
        previous = row.hash
    return {"ok": True, "entries": count, "latest_hash": previous}
