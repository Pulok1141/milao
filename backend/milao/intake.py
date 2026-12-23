"""Getting records in, from signed webhooks and CSV files, exactly once each."""

import csv
import io
import json
from datetime import UTC, date, datetime

from sqlalchemy import insert, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from .db import Base, DepositRow, OrderRow, PaymentRow, SettlementRow, WebhookRow, exclusive
from .domain import DHAKA
from .matching.similarity import clean_trx
from .money import ascii_digits, parse_taka
from .privacy import clean_phone, drop_forgotten
from .say import Say, bangla, told

MAX_ERRORS = 20


class IntakeError(Exception):
    """The records were refused. Nothing from this request was saved."""

    def __init__(self, message: str, rows: list[str] | None = None, conflict: bool = False):
        super().__init__(message)
        self.rows = rows or []
        self.conflict = conflict


# --- reading single values -------------------------------------------------


def _text(value: str) -> str:
    return value.strip()


def _required(value: str) -> str:
    if not value.strip():
        raise ValueError(Say("is empty", "ফাঁকা"))
    return value.strip()


def _choice(*allowed: str):
    def read(value: str) -> str:
        value = value.strip().lower()
        if value not in allowed:
            raise ValueError(
                Say(
                    f"must be {' or '.join(allowed)}, not {value!r}",
                    f"{' অথবা '.join(allowed)} হতে হবে, {value!r} নয়",
                )
            )
        return value

    return read


def _amount(value: str) -> int:
    paisa = parse_taka(value)
    if paisa < 0:
        raise ValueError(Say("cannot be negative", "শূন্যের কম হতে পারে না"))
    return paisa


def _optional_amount(value: str) -> int:
    return _amount(value) if value.strip() else 0


def _moment(value: str) -> datetime:
    """ISO date and time. Without a zone, it is taken as Dhaka time."""
    moment = datetime.fromisoformat(ascii_digits(value.strip()))
    return (moment if moment.tzinfo else moment.replace(tzinfo=DHAKA)).astimezone(UTC)


def _day(value: str) -> date:
    return date.fromisoformat(ascii_digits(value.strip()))


def _trx(value: str) -> str:
    cleaned = clean_trx(value)
    if not cleaned:
        raise ValueError(Say("is empty", "ফাঁকা"))
    return cleaned


# --- file layouts ----------------------------------------------------------

# kind -> (table, columns, key columns, columns a later file may change)
LAYOUTS: dict[str, tuple[type[Base], dict, tuple[str, ...], tuple[str, ...]]] = {
    "orders": (
        OrderRow,
        {
            "ref": _required,
            "provider": _required,
            "channel": _choice("checkout", "manual"),
            "amount": _amount,
            "status": _choice("paid", "unpaid"),
            "created_at": _moment,
            "customer_phone": clean_phone,
            "claimed_trx": _text,
            "refund_amount": _optional_amount,
        },
        ("ref",),
        ("status", "customer_phone", "claimed_trx", "refund_amount"),
    ),
    "payments": (
        PaymentRow,
        {
            "provider": _required,
            "trx_id": _trx,
            "kind": _choice("payment", "refund"),
            "amount": _amount,
            "occurred_at": _moment,
            "payer_phone": clean_phone,
            "order_ref": _text,
            "original_trx": clean_trx,
        },
        ("provider", "trx_id"),
        (),
    ),
    "settlements": (
        SettlementRow,
        {
            "provider": _required,
            "batch": _required,
            "trx_id": _trx,
            "gross": parse_taka,
            "fee": parse_taka,
            "settled_on": _day,
        },
        ("provider", "batch", "trx_id"),
        (),
    ),
    "deposits": (
        DepositRow,
        {"provider": _required, "batch": _required, "amount": parse_taka, "deposited_on": _day},
        ("provider", "batch"),
        (),
    ),
}

SAMPLES = {
    "orders": (
        "ORD-1,nodipay,manual,1310.00,paid,2026-12-18T20:15:00,01000000001,8N7QK2LM4X,\n"
        "ORD-2,shapla,checkout,610.00,unpaid,2026-12-18T20:20:00,01000000002,,\n"
    ),
    "payments": (
        "nodipay,8N7QK2LM4X,payment,1310.00,2026-12-18T20:12:00,01000000001,,\n"
        "shapla,B4T9ZR1W6C,payment,610.00,2026-12-18T20:21:00,01000000002,ORD-2,\n"
    ),
    "settlements": "nodipay,NOD-SAMPLE,8N7QK2LM4X,1310.00,23.58,2026-12-19\n",
    "deposits": "nodipay,NOD-SAMPLE,1286.42,2026-12-20\n",
}


def sample_csv(kind: str) -> str:
    return ",".join(LAYOUTS[kind][1]) + "\n" + SAMPLES[kind]


def import_csv(session: Session, kind: str, content: bytes, providers: set[str]) -> dict:
    """All rows or none. Importing the same file twice adds nothing."""
    table, columns, key_columns, changeable = LAYOUTS[kind]
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IntakeError(
            Say(
                "The file is not UTF-8 text. Save it as CSV UTF-8 and retry.",
                "ফাইলটি UTF-8 নয়। CSV UTF-8 হিসেবে সেভ করে আবার দিন।",
            )
        ) from None
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in reader.fieldnames or []}
    needed = {name for name, read in columns.items() if not _is_optional(read)}
    if missing := sorted(needed - headers):
        names = ", ".join(missing)
        raise IntakeError(
            Say(f"The file is missing these columns: {names}.", f"ফাইলে এই কলামগুলো নেই: {names}।")
        )

    errors: list[str] = []
    rows: dict[tuple, dict] = {}
    for number, raw in enumerate(reader, 2):
        # Cells beyond the last header arrive as a list under None; ignore them.
        raw = {k.strip().lower(): v or "" for k, v in raw.items() if k is not None}
        row = {}
        for name, read in columns.items():
            try:
                row[name] = read(raw.get(name, ""))
            except ValueError as problem:
                errors.append(_at_row(number, problem.args[0], name))
        if len(row) < len(columns):
            continue
        if row["provider"] not in providers:
            code = repr(row["provider"])
            errors.append(
                _at_row(number, Say(f"unknown provider {code}", f"{code} নামে কোনো প্রোভাইডার নেই"))
            )
            continue
        key = tuple(row[k] for k in key_columns)
        if key in rows and rows[key] != row:
            twice = Say(
                f"{' '.join(key)} appears twice with different values",
                f"{' '.join(key)} দুইবার আছে, কিন্তু তথ্য আলাদা",
            )
            errors.append(_at_row(number, twice))
        rows[key] = row
    if errors:
        more = len(errors) - MAX_ERRORS
        rest = [Say(f"and {more} more", f"আরও {bangla(more)}টি")] if more > 0 else []
        raise IntakeError(
            Say(
                "Nothing was imported. Fix these rows and retry.",
                "কিছুই যোগ হয়নি। এই সারিগুলো ঠিক করে আবার দিন।",
            ),
            errors[:MAX_ERRORS] + rest,
        )

    exclusive(session, "run")
    drop_forgotten(session, list(rows.values()))
    return _save(session, table, columns, key_columns, changeable, rows)


def _at_row(number: int, problem: str, column: str = "") -> Say:
    where = f", {column}" if column else ""
    return Say(
        f"Row {number}{where}: {problem}",
        f"সারি {bangla(number)}{where}: {told(problem, 'bn')}",
    )


def _is_optional(read) -> bool:
    return read in (_text, clean_phone, _optional_amount, clean_trx)


def _save(session: Session, table, columns, key_columns, changeable, rows) -> dict:
    fields = [getattr(table, name) for name in columns]
    existing = {}
    for values in session.execute(select(*fields)):
        row = dict(zip(columns, values, strict=True))
        existing[tuple(row[k] for k in key_columns)] = row
    fresh, changed, conflicts = [], [], []
    for key, row in rows.items():
        old = existing.get(key)
        if old is None:
            fresh.append(row)
        elif old != row:
            locked = [c for c in columns if c not in changeable and old[c] != row[c]]
            if locked:
                what, names = " ".join(key), ", ".join(locked)
                conflicts.append(
                    Say(
                        f"{what}: {names} differs from the record",
                        f"{what}: {names} আগের রেকর্ডের সাথে মেলে না",
                    )
                )
            else:
                changed.append((key, row))
    if conflicts:
        raise IntakeError(
            Say(
                "Nothing was imported. These records are already stored with other values.",
                "কিছুই যোগ হয়নি। এই রেকর্ডগুলো আগে থেকেই আছে, কিন্তু অন্য তথ্য নিয়ে।",
            ),
            conflicts[:MAX_ERRORS],
            conflict=True,
        )
    if fresh:
        session.execute(insert(table), fresh)
    for key, row in changed:
        where = [getattr(table, k) == v for k, v in zip(key_columns, key, strict=True)]
        session.execute(update(table).where(*where).values({c: row[c] for c in changeable}))
    return {
        "added": len(fresh),
        "updated": len(changed),
        "unchanged": len(rows) - len(fresh) - len(changed),
    }


def receive_webhook(session: Session, provider: str, body: bytes, body_hash: str) -> str:
    """Store one payment event. Providers resend events, so repeats are normal.

    The unique key decides which of two simultaneous deliveries wins.
    """
    try:
        event = json.loads(body)
        event_id = _required(str(event["event_id"]))[:100]
        data = {k: str(v) for k, v in event["payment"].items()}
        data["provider"] = provider
        row = {name: read(data.get(name, "")) for name, read in LAYOUTS["payments"][1].items()}
        drop_forgotten(session, [row])
    except (ValueError, KeyError, TypeError, AttributeError) as problem:
        raise IntakeError(f"The event could not be read: {problem}") from None

    if not _insert_once(
        session,
        WebhookRow,
        {
            "provider": provider,
            "event_id": event_id,
            "body_hash": body_hash,
            "received_at": datetime.now(UTC),
        },
    ):
        seen = session.get(WebhookRow, (provider, event_id))
        if seen.body_hash != body_hash:
            raise IntakeError("This event ID was already used for other content.", conflict=True)
        return "duplicate"

    if not _insert_once(session, PaymentRow, row | {"booked": False}):
        stored = session.get(PaymentRow, (provider, row["trx_id"]))
        if any(getattr(stored, name) != value for name, value in row.items()):
            raise IntakeError("This TrxID is already stored with other values.", conflict=True)
        return "duplicate"
    return "stored"


def _insert_once(session: Session, table, values: dict) -> bool:
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    statement = dialect.insert(table).values(values).on_conflict_do_nothing()
    # Ask for the row back: a row count is not reliable on every driver.
    return session.execute(statement.returning(table.provider)).first() is not None
