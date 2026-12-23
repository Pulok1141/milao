"""Plain records the engine works on. No database, no web framework."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

# Bangladesh has one time zone and no daylight saving.
DHAKA = timezone(timedelta(hours=6), "Asia/Dhaka")


def local_day(moment: datetime) -> date:
    """The business day in Dhaka. A payment at 1 a.m. belongs to that day, not the UTC one."""
    return moment.astimezone(DHAKA).date()


# Every way money can fail to add up, in the order the dashboard lists them.
CASE_KINDS = (
    "needs_review",
    "paid_not_recorded",
    "claimed_no_payment",
    "trx_reused",
    "duplicate_charge",
    "amount_mismatch",
    "fee_overcharge",
    "not_settled",
    "payout_mismatch",
    "refund_missing",
    "orphan_payment",
)


@dataclass(slots=True, frozen=True)
class Order:
    """What the shop believes."""

    ref: str
    provider: str
    channel: str  # "checkout" (gateway knows the order) or "manual" (customer typed a TrxID)
    amount: int
    status: str  # "unpaid" or "paid"
    created_at: datetime
    customer_phone: str = ""
    claimed_trx: str = ""
    refund_amount: int = 0


@dataclass(slots=True, frozen=True)
class Payment:
    """What the wallet or card provider says happened."""

    provider: str
    trx_id: str
    kind: str  # "payment" or "refund"
    amount: int
    occurred_at: datetime
    payer_phone: str = ""
    order_ref: str = ""
    original_trx: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.provider, self.trx_id)


@dataclass(slots=True, frozen=True)
class SettlementLine:
    """One payment inside a payout the provider says it sent. Refunds are negative."""

    provider: str
    batch: str
    trx_id: str
    gross: int
    fee: int
    settled_on: date


@dataclass(slots=True, frozen=True)
class Deposit:
    """What actually landed in the bank."""

    provider: str
    batch: str
    amount: int
    deposited_on: date


@dataclass(slots=True, frozen=True)
class Contract:
    code: str
    name: str
    fee_bps: int
    settle_days: int


@dataclass(slots=True)
class Snapshot:
    orders: list[Order]
    payments: list[Payment]
    settlements: list[SettlementLine]
    deposits: list[Deposit]


@dataclass(slots=True, frozen=True)
class MatchFound:
    order_ref: str
    provider: str
    trx_id: str
    method: str  # "reference", "scored" or "human"
    confidence: float


@dataclass(slots=True, frozen=True)
class CaseFound:
    kind: str
    subject: str  # order ref, TrxID or batch: whatever the case is about
    provider: str
    amount: int  # paisa at stake
    evidence: dict = field(default_factory=dict, hash=False)

    @property
    def fingerprint(self) -> str:
        return f"{self.kind}:{self.provider}:{self.subject}"
