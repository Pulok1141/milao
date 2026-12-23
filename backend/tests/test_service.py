import threading
from dataclasses import replace
from datetime import timedelta

import pytest
from conftest import NOW, store
from sqlalchemy import select, text, update

from milao import ledger
from milao.db import CaseRow, JournalRow, MatchRow, PaymentRow, SettlementRow
from milao.domain import Deposit, Order, Payment, SettlementLine, Snapshot
from milao.service import DecisionError, approve, decide, run, send_back
from milao.simulator import LIVE_SALE, simulate

OLD = NOW - timedelta(days=9)


@pytest.fixture
def shop(sessions, settings, model):
    """A simulated month, already reconciled once."""
    snap, _ = simulate(settings.contracts, 800, 30, 3, LIVE_SALE, NOW)
    with sessions.begin() as session:
        store(session, snap)
        run(session, settings, model, NOW, "test")
    return snap


def first_case(session, kind, **where):
    query = select(CaseRow).where(CaseRow.kind == kind, CaseRow.status == "open")
    return session.scalars(query.order_by(CaseRow.id)).first()


def test_the_books_explain_every_paisa(sessions, shop):
    with sessions() as session:
        books = ledger.balances(session)
        matched = {(m.provider, m.trx_id) for m in session.scalars(select(MatchRow))}
    assert sum(books.values()) == 0
    paid = [p for p in shop.payments if p.kind == "payment"]
    assert -books["sales"] == sum(p.amount for p in paid if p.key in matched)
    assert -books["unexplained"] == sum(p.amount for p in paid if p.key not in matched)
    assert books["bank"] == sum(d.amount for d in shop.deposits)


def test_running_again_changes_nothing(sessions, settings, model, shop):
    with sessions.begin() as session:
        entries = ledger.verify(session)["entries"]
        again = run(session, settings, model, NOW, "test")
        assert (again.new_matches, again.opened, again.cleared) == (0, 0, 0)
        assert ledger.verify(session)["entries"] == entries


def test_a_decision_on_a_match_moves_the_money(sessions, settings, model, shop):
    with sessions.begin() as session:
        before = ledger.balances(session)
        case = first_case(session, "needs_review")
        choice = case.evidence["candidates"][0]
        settings = replace(settings, approval_limit=10**9)
        decide(session, settings, case.id, "match", "", choice["trx_id"], "analyst")
        after = ledger.balances(session)
        assert after["sales"] - before["sales"] == -choice["amount"]
        assert after["unexplained"] - before["unexplained"] == choice["amount"]
        assert session.get(MatchRow, case.subject).method == "human"
        run(session, settings, model, NOW, "test")
        assert session.get(CaseRow, case.id).status == "resolved"


def test_ruling_out_suggestions_is_remembered(sessions, settings, model, shop):
    settings = replace(settings, approval_limit=10**9)
    with sessions.begin() as session:
        case = first_case(session, "needs_review")
        ruled_out = {c["trx_id"] for c in case.evidence["candidates"]}
        decide(session, settings, case.id, "none_of_these", "", "", "analyst")
        run(session, settings, model, NOW, "test")
        case = session.get(CaseRow, case.id)
        if case.status == "open":  # other payments may still be possible
            assert not ruled_out & {c["trx_id"] for c in case.evidence["candidates"]}
        assert session.get(MatchRow, case.subject) is None


def test_large_amounts_need_a_second_person(sessions, settings, shop):
    settings = replace(settings, approval_limit=0)
    with sessions.begin() as session:
        case = first_case(session, "claimed_no_payment")
        decide(session, settings, case.id, "hold_order", "", "", "ana")
        assert case.status == "pending"
        with pytest.raises(DecisionError, match="someone else"):
            approve(session, case.id, "ana")
        send_back(session, case.id, "boss")
        assert case.status == "open"
        decide(session, settings, case.id, "hold_order", "", "", "ana")
        approve(session, case.id, "boss")
        assert (case.status, case.decided_by) == ("resolved", "boss")
        with pytest.raises(DecisionError, match="already resolved"):
            decide(session, settings, case.id, "hold_order", "", "", "ana")


def test_impossible_decisions_are_refused(sessions, settings, shop):
    with sessions.begin() as session:
        review = first_case(session, "needs_review")
        for action, note, trx in (
            ("refund_customer", "", ""),
            ("dismiss", "  ", ""),
            ("match", "", ""),
            ("match", "", "NOTONTHELIST"),
        ):
            with pytest.raises(DecisionError):
                decide(session, settings, review.id, action, note, trx, "ana")
        with pytest.raises(DecisionError):
            decide(session, settings, 10**6, "dismiss", "x", "", "ana")


def test_a_claim_is_withdrawn_when_the_provider_pays(sessions, settings, model):
    order = Order("ORD-1", "nodipay", "checkout", 100000, "paid", OLD)
    payment = Payment("nodipay", "PAY0000001", "payment", 100000, OLD, order_ref="ORD-1")
    with sessions.begin() as session:
        store(session, Snapshot([order], [payment], [], []))
        run(session, settings, model, NOW, "test")
        case = first_case(session, "not_settled")
        decide(session, settings, case.id, "claim_from_provider", "", "", "ana")
        assert ledger.balances(session)["claims:nodipay"] == 100000

        day = NOW.date()
        line = SettlementLine("nodipay", "B9", "PAY0000001", 100000, 1800, day)
        deposit = Deposit("nodipay", "B9", 98200, day)
        store(session, Snapshot([], [], [line], [deposit]))
        run(session, settings, model, NOW, "test")
        assert session.get(CaseRow, case.id).status == "recovered"
        books = ledger.balances(session)
        assert books["claims:nodipay"] == books["owed:nodipay"] == 0
        assert books["bank"] == 98200


def test_a_late_payment_clears_the_case(sessions, settings, model):
    order = Order("ORD-1", "nodipay", "checkout", 100000, "paid", NOW - timedelta(hours=5))
    payment = Payment("nodipay", "PAY0000001", "payment", 100000, NOW, order_ref="ORD-1")
    with sessions.begin() as session:
        store(session, Snapshot([order], [], [], []))
        assert run(session, settings, model, NOW, "test").opened == 1
        store(session, Snapshot([], [payment], [], []))
        assert run(session, settings, model, NOW, "test").cleared == 1


def test_a_deposit_waits_for_its_settlement_file(sessions, settings, model):
    with sessions.begin() as session:
        store(session, Snapshot([], [], [], [Deposit("nodipay", "B1", 98200, NOW.date())]))
        run(session, settings, model, NOW, "test")
        assert ledger.balances(session) == {}
        session.add(
            SettlementRow(
                provider="nodipay",
                batch="B1",
                trx_id="PAY0000001",
                gross=100000,
                fee=1800,
                settled_on=NOW.date(),
            )
        )
        session.flush()
        run(session, settings, model, NOW, "test")
        assert ledger.balances(session)["bank"] == 98200


def test_unbalanced_and_repeated_entries_are_refused(sessions):
    with sessions() as session:
        with pytest.raises(ValueError, match="balance"):
            ledger.post(session, "x", "x", {"bank": 5, "sales": -4}, "test")
        ledger.post(session, "once", "x", {"bank": 5, "sales": -5}, "test")
        with pytest.raises(Exception, match="(?i)unique"):
            ledger.post(session, "once", "x", {"bank": 5, "sales": -5}, "test")


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE journal SET memo = 'nothing to see' WHERE seq = 2",
        "UPDATE journal SET posted_by = 'someone else' WHERE seq = 2",
        "DELETE FROM journal WHERE seq = 2",
    ],
)
def test_tampering_is_noticed(sessions, damage):
    with sessions.begin() as session:
        for n in range(4):
            ledger.post(session, f"e{n}", "sale", {"bank": 100, "sales": -100}, "test")
        assert ledger.verify(session)["ok"]
    with sessions.begin() as session:
        session.execute(text(damage))
    with sessions() as session:
        report = ledger.verify(session)
        assert not report["ok"] and report["entries"] == 2


def test_changed_amounts_are_noticed(sessions):
    with sessions.begin() as session:
        ledger.post(session, "e", "sale", {"bank": 100, "sales": -100}, "test")
        session.execute(update(JournalRow).values(lines={"bank": 900, "sales": -900}))
    with sessions() as session:
        assert not ledger.verify(session)["ok"]


def test_two_people_deciding_at_once(sessions, settings, shop):
    """Only one decision wins, and the money moves once."""
    with sessions() as session:
        case_id = first_case(session, "not_settled").id
        entries = ledger.verify(session)["entries"]
    settings = replace(settings, approval_limit=10**9)
    outcomes, barrier = [], threading.Barrier(6)

    def attempt(n):
        barrier.wait()
        try:
            with sessions.begin() as session:
                decide(session, settings, case_id, "claim_from_provider", "", "", f"person{n}")
            outcomes.append("done")
        except DecisionError:
            outcomes.append("refused")

    threads = [threading.Thread(target=attempt, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["done"] + ["refused"] * 5
    with sessions() as session:
        report = ledger.verify(session)
        assert report["ok"] and report["entries"] == entries + 1


def test_runs_at_the_same_time_book_money_once(sessions, settings, model):
    snap, _ = simulate(settings.contracts, 300, 10, 9, LIVE_SALE, NOW)
    with sessions.begin() as session:
        store(session, snap)
    errors = []

    def attempt():
        try:
            with sessions.begin() as session:
                run(session, settings, model, NOW, "test")
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with sessions() as session:
        assert ledger.verify(session)["ok"]
        assert ledger.balances(session)["bank"] == sum(d.amount for d in snap.deposits)
        assert not session.scalars(select(PaymentRow).where(PaymentRow.booked.is_(False))).all()
