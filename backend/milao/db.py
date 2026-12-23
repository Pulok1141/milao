"""Tables and connections. Works on PostgreSQL, and on SQLite for a quick start."""

from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Engine,
    ForeignKey,
    Index,
    Integer,
    String,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from . import crypto
from .config import Settings
from .crypto import Sealed, SealedJSON


class UTCDateTime(TypeDecorator):
    """SQLite forgets time zones; this puts UTC back."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime")
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime, dict: JSON, list: JSON, int: BigInteger}


# SQLite only auto-numbers a column declared exactly INTEGER.
ID = BigInteger().with_variant(Integer, "sqlite")


class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(ID, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))  # viewer, analyst, approver or owner
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(default=True)
    must_change: Mapped[bool] = mapped_column(default=False)  # still on a starting password
    totp_secret: Mapped[str] = mapped_column(Sealed("users.totp_secret"), default="")
    totp_step: Mapped[int] = mapped_column(default=0)  # last code used, so none works twice
    recovery: Mapped[list] = mapped_column(default=list)  # hashes of unused recovery codes


class SessionRow(Base):
    """One signed-in device. Deleting the row signs it out at once."""

    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(16), unique=True)  # safe to show; the hash is not
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    device: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime]
    seen_at: Mapped[datetime]


class ThrottleRow(Base):
    """Counts attempts in the database, so every copy of the server shares the count."""

    __tablename__ = "throttle"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int]
    resets_at: Mapped[datetime]


class HistoryRow(Base):
    """Who did what. Chained like the journal, so it cannot be quietly edited."""

    __tablename__ = "history"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    at: Mapped[datetime]
    who: Mapped[str] = mapped_column(String(200), index=True)
    action: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[dict]
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class ForgottenRow(Base):
    """A keyed fingerprint of a number a customer asked us to erase, so that
    importing an old file again does not bring it back."""

    __tablename__ = "forgotten"
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[datetime]


class OrderRow(Base):
    __tablename__ = "orders"
    ref: Mapped[str] = mapped_column(String(60), primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    channel: Mapped[str] = mapped_column(String(10))
    amount: Mapped[int]
    status: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime]
    customer_phone: Mapped[str] = mapped_column(Sealed("orders.customer_phone"), default="")
    claimed_trx: Mapped[str] = mapped_column(String(60), default="")
    refund_amount: Mapped[int] = mapped_column(default=0)


class PaymentRow(Base):
    __tablename__ = "payments"
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    trx_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    amount: Mapped[int]
    occurred_at: Mapped[datetime]
    payer_phone: Mapped[str] = mapped_column(Sealed("payments.payer_phone"), default="")
    order_ref: Mapped[str] = mapped_column(String(60), default="")
    original_trx: Mapped[str] = mapped_column(String(60), default="")
    booked: Mapped[bool] = mapped_column(default=False)


class SettlementRow(Base):
    __tablename__ = "settlements"
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    batch: Mapped[str] = mapped_column(String(60), primary_key=True)
    trx_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    gross: Mapped[int]
    fee: Mapped[int]
    settled_on: Mapped[date]


class DepositRow(Base):
    __tablename__ = "deposits"
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    batch: Mapped[str] = mapped_column(String(60), primary_key=True)
    amount: Mapped[int]
    deposited_on: Mapped[date]
    booked: Mapped[bool] = mapped_column(default=False)


class WebhookRow(Base):
    """Every event a provider has sent, so a repeat is recognised."""

    __tablename__ = "webhook_events"
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    body_hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime]


class MatchRow(Base):
    __tablename__ = "matches"
    # The two constraints are the last line of defence: one order, one payment.
    __table_args__ = (UniqueConstraint("provider", "trx_id"),)
    order_ref: Mapped[str] = mapped_column(ForeignKey("orders.ref"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    trx_id: Mapped[str] = mapped_column(String(60))
    method: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float]
    decided_by: Mapped[str] = mapped_column(String(200))
    decided_at: Mapped[datetime]


class RejectionRow(Base):
    """A person said this payment is not for this order."""

    __tablename__ = "rejections"
    order_ref: Mapped[str] = mapped_column(String(60), primary_key=True)
    trx_id: Mapped[str] = mapped_column(String(60), primary_key=True)


class RunRow(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(ID, primary_key=True)
    as_of: Mapped[datetime]
    started_by: Mapped[str] = mapped_column(String(200))
    seconds: Mapped[float]
    orders: Mapped[int]
    payments: Mapped[int]
    new_matches: Mapped[int]
    opened: Mapped[int]
    cleared: Mapped[int]


class CaseRow(Base):
    __tablename__ = "cases"
    __table_args__ = (Index("ix_cases_status_kind", "status", "kind"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(60))
    provider: Mapped[str] = mapped_column(String(30))
    amount: Mapped[int]
    # open, pending (waiting for a second person), resolved, cleared, recovered
    status: Mapped[str] = mapped_column(String(10), default="open")
    evidence: Mapped[dict] = mapped_column(SealedJSON("cases.evidence"))
    opened_at: Mapped[datetime]
    action: Mapped[str] = mapped_column(String(30), default="")
    action_trx: Mapped[str] = mapped_column(String(60), default="")
    note: Mapped[str] = mapped_column(String(1000), default="")
    proposed_by: Mapped[str] = mapped_column(String(200), default="")
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    closed_at: Mapped[datetime | None]


class JournalRow(Base):
    __tablename__ = "journal"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    at: Mapped[datetime]
    source: Mapped[str] = mapped_column(String(100), unique=True)
    memo: Mapped[str] = mapped_column(String(500))
    lines: Mapped[dict]  # account -> paisa; debits positive, credits negative
    posted_by: Mapped[str] = mapped_column(String(200))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


def make_engine(url: str, foreign_keys: bool = True) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
    engine = create_engine(url, connect_args={"timeout": 30, "check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(connection, _):
        connection.isolation_level = None  # we issue BEGIN ourselves, below
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")

    @event.listens_for(engine, "begin")
    def _begin(connection):
        # Take the write lock up front, so two writers queue instead of failing.
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def connect(settings: Settings) -> tuple[Engine, sessionmaker[Session]]:
    """Load the keys, bring the tables up to date, and hand back a session factory."""
    crypto.use(settings.vault)
    upgrade(settings.database_url)
    engine = make_engine(settings.database_url)
    return engine, sessionmaker(engine, expire_on_commit=False)


def upgrade(url: str) -> None:
    """Run any database upgrades that have not run yet. Safe to call from every server."""
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    # SQLite rebuilds a table to change it, which foreign keys would mistake for a deletion.
    engine = make_engine(url, foreign_keys=False)
    try:
        with engine.begin() as connection:
            if connection.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('milao:upgrade'))"))
            tables = set(inspect(connection).get_table_names())
            config.attributes["connection"] = connection
            if "orders" in tables and "alembic_version" not in tables:
                command.stamp(config, "0001")  # made by Milao 1.0, before upgrades existed
            command.upgrade(config, "head")
    finally:
        engine.dispose()


def exclusive(session: Session, name: str) -> None:
    """Hold a named lock until this transaction ends. SQLite already has one writer."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:n))"), {"n": f"milao:{name}"})
