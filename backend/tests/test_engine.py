import random
from dataclasses import replace
from datetime import date, timedelta

import pytest
from conftest import NOW
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from milao.config import Settings
from milao.domain import Deposit, Order, Payment, SettlementLine, Snapshot
from milao.engine import reconcile
from milao.matching.matcher import Model
from milao.simulator import LIVE_SALE, MESSY, NORMAL, simulate

CONTRACTS = Settings().contracts
MODEL = Model.load()
AT = NOW - timedelta(days=2)

ORDER = Order("ORD-1", "nodipay", "manual", 131000, "paid", AT, "01711111111", "8N7QK2LM4X")
PAYMENT = Payment("nodipay", "8N7QK2LM4X", "payment", 131000, AT, "01711111111")
SETTLED = SettlementLine("nodipay", "B1", "8N7QK2LM4X", 131000, 2358, date(2026, 12, 19))
DEPOSIT = Deposit("nodipay", "B1", 128642, date(2026, 12, 20))


def check(orders=(ORDER,), payments=(PAYMENT,), settlements=(SETTLED,), deposits=(DEPOSIT,), **kw):
    snap = Snapshot(list(orders), list(payments), list(settlements), list(deposits))
    return reconcile(snap, CONTRACTS, MODEL, NOW, **kw)


def kinds(result) -> dict[str, int]:
    return {c.kind: c.amount for c in result.cases}


def test_a_clean_sale_raises_nothing():
    result = check()
    assert [m.trx_id for m in result.matches] == ["8N7QK2LM4X"]
    assert result.cases == []


def test_a_mistyped_id_still_matches():
    result = check(orders=[replace(ORDER, claimed_trx="8n7qk2lm4 x")])
    assert result.cases == [] and len(result.matches) == 1


def test_paid_but_not_recorded():
    assert kinds(check(orders=[replace(ORDER, status="unpaid")])) == {"paid_not_recorded": 131000}


def test_a_made_up_trx_id():
    fake = replace(ORDER, ref="ORD-2", claimed_trx="FAKE12345Z", customer_phone="01999999999")
    assert kinds(check(orders=[ORDER, fake])) == {"claimed_no_payment": 131000}


def test_one_trx_id_used_for_two_orders():
    thief = replace(ORDER, ref="ORD-2", customer_phone="01999999999")
    result = check(orders=[ORDER, thief])
    assert [(c.kind, c.subject) for c in result.cases] == [("trx_reused", "ORD-2")]
    assert [m.order_ref for m in result.matches] == ["ORD-1"]


def test_charged_twice_at_checkout():
    order = replace(ORDER, channel="checkout", claimed_trx="")
    first = replace(PAYMENT, order_ref="ORD-1")
    second = replace(first, trx_id="SECOND0001", occurred_at=AT + timedelta(seconds=9))
    lines = [SETTLED, replace(SETTLED, trx_id="SECOND0001")]
    result = check([order], [second, first], lines, [replace(DEPOSIT, amount=2 * 128642)])
    assert kinds(result) == {"duplicate_charge": 131000}
    assert result.matches[0].trx_id == "8N7QK2LM4X"


def test_customer_forgot_the_delivery_charge():
    result = check(
        payments=[replace(PAYMENT, amount=125000)],
        settlements=[replace(SETTLED, gross=125000, fee=2250)],
        deposits=[replace(DEPOSIT, amount=122750)],
    )
    assert kinds(result) == {"amount_mismatch": 6000}


def test_provider_took_too_much():
    result = check(
        settlements=[replace(SETTLED, fee=2620)], deposits=[replace(DEPOSIT, amount=128380)]
    )
    assert kinds(result) == {"fee_overcharge": 262}


def test_refund_lines_are_not_a_fee_problem():
    refund = Payment("nodipay", "REFUND0001", "refund", 131000, AT, original_trx="8N7QK2LM4X")
    line = replace(SETTLED, trx_id="REFUND0001", gross=-131000, fee=0)
    result = check(
        [replace(ORDER, refund_amount=131000)],
        [PAYMENT, refund],
        [SETTLED, line],
        [replace(DEPOSIT, amount=-2358)],
    )
    assert result.cases == []


def test_provider_is_holding_the_money():
    old = AT - timedelta(days=5)
    result = check([replace(ORDER, created_at=old)], [replace(PAYMENT, occurred_at=old)], [], [])
    assert kinds(result) == {"not_settled": 131000}


def test_deposit_came_up_short():
    assert kinds(check(deposits=[replace(DEPOSIT, amount=100000)])) == {"payout_mismatch": 28642}


def test_missing_deposit_waits_before_it_is_a_problem():
    assert check(deposits=[]).cases == []
    late = [replace(SETTLED, settled_on=date(2026, 12, 17))]
    assert kinds(check(settlements=late, deposits=[])) == {"payout_mismatch": 128642}


def test_refund_promised_but_never_sent():
    assert kinds(check(orders=[replace(ORDER, refund_amount=50000)])) == {"refund_missing": 50000}


def test_money_nobody_can_explain():
    stray = replace(PAYMENT, trx_id="STRAY00001", amount=77700, payer_phone="01888888888")
    line = replace(SETTLED, trx_id="STRAY00001", gross=77700, fee=1399)
    result = check([], [stray], [line], [replace(DEPOSIT, amount=76301)])
    assert kinds(result) == {"orphan_payment": 77700}


def test_two_strangers_paying_the_same_amount_are_not_guessed():
    """Nobody sent a TrxID and nobody paid from their own phone. A person must decide."""
    orders = [
        replace(ORDER, ref=f"ORD-{n}", claimed_trx="", customer_phone=f"0170000000{n}")
        for n in (1, 2)
    ]
    payments = [
        replace(PAYMENT, trx_id=f"PAY000000{n}", payer_phone=f"0180000000{n}") for n in (1, 2)
    ]
    lines = [replace(SETTLED, trx_id=p.trx_id) for p in payments]
    result = check(orders, payments, lines, [replace(DEPOSIT, amount=2 * 128642)])
    assert result.matches == []
    assert [c.kind for c in result.cases] == ["needs_review", "needs_review"]

    ruled_out = check(
        orders[:1],
        payments[:1],
        lines[:1],
        forbidden=frozenset({("ORD-1", "PAY0000001")}),
    )
    assert ruled_out.matches == []
    assert "needs_review" not in kinds(ruled_out)


def test_the_business_day_is_the_one_in_dhaka():
    # 19:00 UTC on the 16th is 1 a.m. on the 17th in Dhaka, so it is due on the 18th
    # and, with a day of grace, only late from the 20th.
    late_night = NOW.replace(day=16, hour=19)
    order, payment = (
        replace(ORDER, created_at=late_night),
        replace(PAYMENT, occurred_at=late_night),
    )
    snap = Snapshot([order], [payment], [], [])
    assert reconcile(snap, CONTRACTS, MODEL, NOW.replace(day=19)).cases == []
    assert len(reconcile(snap, CONTRACTS, MODEL, NOW.replace(day=20)).cases) == 1


@pytest.mark.parametrize("noise", [NORMAL, LIVE_SALE, MESSY])
def test_a_second_run_adds_nothing(noise):
    """Earlier matches must not make the engine more confident about the rest."""
    snap, _ = simulate(CONTRACTS, 1500, 30, 5, noise, NOW)
    first = reconcile(snap, CONTRACTS, MODEL, NOW)
    pinned = {m.order_ref: (m.provider, m.trx_id) for m in first.matches}
    second = reconcile(snap, CONTRACTS, MODEL, NOW, pinned)
    assert second.matches == []
    assert [c.fingerprint for c in second.cases] == [c.fingerprint for c in first.cases]


@hypothesis_settings(max_examples=15, deadline=None)
@given(st.integers(0, 10**6), st.randoms(use_true_random=False))
def test_the_order_of_records_does_not_matter(seed, rng: random.Random):
    snap, _ = simulate(CONTRACTS, 250, 10, seed, LIVE_SALE, NOW)
    expected = reconcile(snap, CONTRACTS, MODEL, NOW)
    for records in (snap.orders, snap.payments, snap.settlements, snap.deposits):
        rng.shuffle(records)
    shuffled = reconcile(snap, CONTRACTS, MODEL, NOW)
    assert shuffled.matches == expected.matches
    assert [c.fingerprint for c in shuffled.cases] == [c.fingerprint for c in expected.cases]


@hypothesis_settings(max_examples=15, deadline=None)
@given(st.integers(0, 10**6))
def test_no_payment_is_ever_used_twice(seed):
    snap, _ = simulate(CONTRACTS, 250, 10, seed, MESSY, NOW)
    matches = reconcile(snap, CONTRACTS, MODEL, NOW).matches
    assert len({m.trx_id for m in matches}) == len({m.order_ref for m in matches}) == len(matches)


@pytest.mark.parametrize(
    "kind", ["duplicate_charge", "fee_overcharge", "not_settled", "payout_mismatch"]
)
def test_planted_faults_are_found(kind):
    """Faults that need no judgement must all be found, with no false alarms."""
    planted, raised = set(), set()
    for seed in (77, 78, 79):
        snap, truth = simulate(CONTRACTS, 3000, 30, seed, NORMAL, NOW)
        cases = reconcile(snap, CONTRACTS, MODEL, NOW).cases
        planted |= {(seed, f) for f in truth.faults if f.startswith(f"{kind}:")}
        raised |= {(seed, c.fingerprint) for c in cases if c.kind == kind}
    assert planted and planted == raised
