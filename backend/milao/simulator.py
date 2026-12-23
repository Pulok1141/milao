"""A pretend shop whose mistakes are all known.

Every order, payment and deposit is invented. Because the simulator plants each
fault itself, it can hand over the right answers, and the benchmark can say
exactly how many faults were found, missed or imagined.
"""

import random
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from .domain import Contract, Deposit, Order, Payment, SettlementLine, Snapshot, local_day
from .money import fee_for

_ID_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_PRICES = (350, 450, 490, 550, 650, 750, 850, 990, 1150, 1250, 1450, 1850, 2200, 2750, 3500, 6900)
_DELIVERY = (60, 60, 80, 120)
_LOOKALIKE = {"O": "0", "0": "O", "I": "1", "1": "I", "S": "5", "5": "S", "B": "8", "8": "B"}


@dataclass(frozen=True)
class Noise:
    """How careless customers are, and how often each party makes a mistake."""

    manual_share: float = 0.45
    live_share: float = 0.0  # of orders placed during a live sale of one item
    typo: float = 0.10
    missing_id: float = 0.07
    partial_id: float = 0.04
    other_phone: float = 0.18  # paid from a relative's or friend's wallet
    abandoned: float = 0.06
    lost_webhook: float = 0.012
    fake_claim: float = 0.010
    reused_claim: float = 0.008
    duplicate_charge: float = 0.006
    wrong_amount: float = 0.012
    refund: float = 0.03
    refund_lost: float = 0.12  # of the refunds
    orphan: float = 0.004
    unsettled: float = 0.004
    bad_fee_batch: float = 0.06
    short_deposit: float = 0.05


NORMAL = Noise()
# Facebook live sales: hundreds of people buy the same item at the same price
# in the same hour, and many pay from someone else's wallet.
LIVE_SALE = replace(
    NORMAL, manual_share=0.85, live_share=0.7, missing_id=0.12, partial_id=0.06, other_phone=0.30
)
# Customers far more careless than anything the model was calibrated on.
MESSY = replace(LIVE_SALE, typo=0.25, missing_id=0.25, partial_id=0.12, other_phone=0.50)


@dataclass
class Truth:
    matches: dict[str, tuple[str, str]] = field(default_factory=dict)  # order -> payment
    faults: set[str] = field(default_factory=set)  # fingerprints the engine should raise


def simulate(
    contracts: dict[str, Contract],
    orders: int = 2000,
    days: int = 30,
    seed: int = 1,
    noise: Noise = NORMAL,
    end: datetime | None = None,
) -> tuple[Snapshot, Truth]:
    rng = random.Random(seed)
    end = end or datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    start = end - timedelta(days=days)
    codes = sorted(contracts)
    phones = [
        # No Bangladeshi operator uses 010, so these can never be someone's number.
        f"010{rng.randrange(10**8):08d}"
        for _ in range(orders // 2 + 5)
    ]
    used: set[str] = set()
    snap, truth = Snapshot([], [], [], []), Truth()

    def new_id() -> str:
        while True:
            trx = "".join(rng.choices(_ID_CHARS, k=10))
            if trx not in used:
                used.add(trx)
                return trx

    def fault(kind: str, provider: str, subject: str) -> None:
        truth.faults.add(f"{kind}:{provider}:{subject}")

    sales = [
        (start + timedelta(days=rng.randrange(days), hours=14), rng.choice(_PRICES))
        for _ in range(max(1, days // 4))
    ]
    moments: list[tuple[datetime, int | None]] = []
    for _ in range(orders):
        if rng.random() < noise.live_share:
            opens, price = rng.choice(sales)
            moments.append((opens + timedelta(minutes=rng.uniform(0, 90)), price))
        else:
            moments.append((start + timedelta(seconds=rng.uniform(0, days * 86400)), None))
    moments.sort(key=lambda m: m[0])
    earlier_manual: list[Payment] = []
    for n, (at, live_price) in enumerate(moments):
        ref = f"ORD-{10001 + n}"
        provider = rng.choice(codes)
        phone = rng.choice(phones)
        quantity = rng.choices((1, 2, 3), (80, 15, 5))[0]
        amount = ((live_price or rng.choice(_PRICES)) * quantity + rng.choice(_DELIVERY)) * 100
        manual = rng.random() < noise.manual_share
        order = Order(ref, provider, "manual" if manual else "checkout", amount, "paid", at, phone)
        roll = rng.random()

        if roll < noise.abandoned:
            snap.orders.append(replace(order, status="unpaid"))
            continue
        roll -= noise.abandoned
        if roll < noise.fake_claim:
            claim = new_id() if manual else ""
            snap.orders.append(replace(order, claimed_trx=claim))
            fault("claimed_no_payment", provider, ref)
            continue
        roll -= noise.fake_claim
        if manual and roll < noise.reused_claim:
            recent = [p for p in earlier_manual[-60:] if p.provider == provider]
            if recent:
                old = rng.choice(recent)
                snap.orders.append(replace(order, claimed_trx=old.trx_id))
                fault("trx_reused", provider, ref)
                continue

        paid = amount
        if rng.random() < noise.wrong_amount:
            # Forgot the delivery charge, or rounded up.
            paid = amount + rng.choice((-12000, -8000, -6000, -6000, 1000, 5000))
        gap = rng.uniform(-0.5, 3) if manual else rng.uniform(0.01, 0.2)
        paid_at = min(at + timedelta(hours=gap), end)
        payer = rng.choice(phones) if manual and rng.random() < noise.other_phone else phone
        payment = Payment(
            provider, new_id(), "payment", paid, paid_at, payer, "" if manual else ref
        )
        snap.payments.append(payment)
        truth.matches[ref] = payment.key
        if paid != amount:
            fault("amount_mismatch", provider, ref)
        if manual:
            earlier_manual.append(payment)
            order = replace(order, claimed_trx=_typed(rng, payment.trx_id, noise))
        if rng.random() < noise.lost_webhook:
            order = replace(order, status="unpaid")
            if end - paid_at > timedelta(hours=1):
                fault("paid_not_recorded", provider, ref)
        elif not manual and rng.random() < noise.duplicate_charge:
            again = replace(
                payment,
                trx_id=new_id(),
                occurred_at=paid_at + timedelta(seconds=rng.randint(5, 90)),
            )
            snap.payments.append(again)
            fault("duplicate_charge", provider, again.trx_id)
        if order.status == "paid" and rng.random() < noise.refund:
            back = paid if rng.random() < 0.7 else paid // 200 * 100
            order = replace(order, refund_amount=back)
            if rng.random() < noise.refund_lost:
                fault("refund_missing", provider, ref)
            else:
                refund_at = min(paid_at + timedelta(hours=rng.uniform(1, 48)), end)
                snap.payments.append(
                    Payment(
                        provider,
                        new_id(),
                        "refund",
                        back,
                        refund_at,
                        payer,
                        payment.order_ref,
                        payment.trx_id,
                    )
                )
        snap.orders.append(order)

    for _ in range(round(orders * noise.orphan)):
        at = start + timedelta(seconds=rng.uniform(0, days * 86400))
        amount = rng.randint(100, 5000) * 100 + rng.choice((0, 0, 50))
        stray = Payment(rng.choice(codes), new_id(), "payment", amount, at, rng.choice(phones))
        snap.payments.append(stray)
        if end - at > timedelta(hours=24):
            fault("orphan_payment", stray.provider, stray.trx_id)

    _settle(rng, snap, contracts, noise, end, fault)
    return snap, truth


def _typed(rng: random.Random, real: str, noise: Noise) -> str:
    """The TrxID as the customer sends it."""
    roll = rng.random()
    if roll < noise.missing_id:
        return ""
    roll -= noise.missing_id
    if roll < noise.partial_id:
        return real[-rng.choice((4, 5, 6)) :]
    roll -= noise.partial_id
    if roll >= noise.typo:
        return real.lower() if rng.random() < 0.15 else real
    chars = list(real)
    for _ in range(rng.choices((1, 2), (80, 20))[0]):
        i = rng.randrange(len(chars))
        mistake = rng.choice(("lookalike", "lookalike", "swap", "drop", "wrong"))
        if mistake == "lookalike":
            spots = [k for k, ch in enumerate(chars) if ch in _LOOKALIKE]
            if spots:
                i = rng.choice(spots)
                chars[i] = _LOOKALIKE[chars[i]]
                continue
        if mistake == "swap" and i + 1 < len(chars):
            chars[i], chars[i + 1] = chars[i + 1], chars[i]
        elif mistake == "drop":
            del chars[i]
        else:
            chars[i] = rng.choice(_ID_CHARS)
    return "".join(chars)


def _settle(rng, snap: Snapshot, contracts, noise: Noise, end: datetime, fault) -> None:
    today = local_day(end)
    batches: dict[tuple, list[Payment]] = {}
    for p in snap.payments:
        due = local_day(p.occurred_at) + timedelta(days=contracts[p.provider].settle_days)
        if p.kind == "payment" and rng.random() < noise.unsettled:
            if today > due + timedelta(days=1):
                fault("not_settled", p.provider, p.trx_id)
            continue
        if due < today:
            batches.setdefault((p.provider, due), []).append(p)

    for (provider, day), items in sorted(batches.items()):
        batch = f"{provider[:3].upper()}-{day:%Y%m%d}"
        bps = contracts[provider].fee_bps
        if rng.random() < noise.bad_fee_batch:
            bps += rng.choice((10, 20, 35))
            fault("fee_overcharge", provider, batch)
        net = 0
        for p in items:
            gross = p.amount if p.kind == "payment" else -p.amount
            # Fees are not handed back on refunds.
            fee = fee_for(gross, bps) if gross > 0 else 0
            net += gross - fee
            snap.settlements.append(SettlementLine(provider, batch, p.trx_id, gross, fee, day))
        paid_on = day + timedelta(days=1)
        if rng.random() < noise.short_deposit:
            if rng.random() < 0.3:
                if today > day + timedelta(days=2):
                    fault("payout_mismatch", provider, batch)
                continue  # the deposit never arrives
            net -= rng.choice(items).amount
            if paid_on <= today:
                fault("payout_mismatch", provider, batch)
        if paid_on <= today:
            snap.deposits.append(Deposit(provider, batch, net, paid_on))
