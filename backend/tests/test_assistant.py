import io
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from conftest import NOW
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import func, select

from milao import excel, explain, insights, messages, reports
from milao.assistant import topics
from milao.assistant.claude import Reply, numbers
from milao.config import Settings
from milao.crypto import use
from milao.db import CaseRow, OrderRow, PaymentRow, connect
from milao.demo import DEMO_PASSWORD, reset
from milao.domain import CASE_KINDS, DHAKA
from milao.matching.matcher import FEATURES
from milao.service import run
from milao.web import create_app


@pytest.fixture(scope="module")
def demo(tmp_path_factory, model):
    """One demo shop for the whole file: these tests only read it."""
    path = tmp_path_factory.mktemp("demo") / "demo.db"
    settings = Settings(database_url=f"sqlite:///{path}", demo=True)
    engine, sessions = connect(settings)
    with sessions.begin() as session:
        reset(session, settings, model, orders=1500)
    yield settings, sessions
    engine.dispose()


@pytest.fixture
def desk(demo):
    settings, sessions = demo
    use(settings.vault)
    with sessions() as session:
        last = session.scalar(select(func.max(PaymentRow.occurred_at)))
        yield topics.Desk(session, settings, last, "analyst")


@pytest.mark.parametrize(
    ("question", "topic"),
    [
        ("What doesn't add up?", "problems"),
        ("কত টাকা মিলছে না?", "problems"),
        ("hisab mile na keno", "problems"),
        ("What should I do first today?", "first"),
        ("আজ আগে কী করব?", "first"),
        ("ki korbo age", "first"),
        ("Who owes me money?", "owed"),
        ("কার কাছে টাকা পাওনা?", "owed"),
        ("When will the money arrive?", "expected"),
        ("টাকা কবে আসবে?", "expected"),
        ("taka kobe ashbe", "expected"),
        ("How much did we receive today?", "received"),
        ("আজ কত বিক্রি হলো?", "received"),
        ("How much have we paid in fees?", "fees"),
        ("কত টাকা ফি কেটেছে?", "fees"),
        ("Any refunds left to send?", "refunds"),
        ("কয়টা রিফান্ড বাকি?", "refunds"),
        ("What is waiting for approval?", "approvals"),
        ("অনুমোদনের অপেক্ষায় কী আছে?", "approvals"),
        ("Were there any unusual days?", "unusual"),
        ("How accurate are you?", "accuracy"),
        ("আপনার ওপর ভরসা করা যায়?", "accuracy"),
        ("What is Milao?", "how"),
        ("মিলাও কী?", "how"),
        ("What is the capital of France?", "unknown"),
    ],
)
def test_questions_are_understood(desk, question, topic):
    assert topics.understand(desk, question)[0] == topic
    found = topics.answer(desk, topic, "")
    assert str(found.text) and found.text.bn
    assert not any("0" <= ch <= "9" for ch in found.text.bn.replace("TrxID", ""))


def test_a_question_can_name_a_kind_a_provider_or_a_record(desk):
    assert topics.understand(desk, "who was charged twice?") == ("problems", "duplicate_charge")
    assert topics.understand(desk, "how much does Shapla owe us") == ("owed", "shapla")
    assert topics.understand(desk, "show me case 12") == ("case", "12")
    assert topics.understand(desk, "কেস ১২ দেখাও") == ("case", "12")
    ref = desk.session.scalar(select(OrderRow.ref).limit(1))
    trx = desk.session.scalar(select(PaymentRow.trx_id).limit(1))
    for record in (ref, ref.lower(), trx):
        topic, found = topics.understand(desk, f"what happened to {record}?")
        assert topic == "find" and str(topics.answer(desk, topic, found).text)


def test_answers_agree_with_the_records(desk):
    live = CaseRow.status.in_(("open", "pending"))
    amount = desk.session.scalar(select(func.sum(CaseRow.amount)).where(live))
    from milao.words import taka

    assert str(taka(amount)) in topics.answer(desk, "problems", "").text


def talk_saying(answer, topic="problems", stop="end_turn", seen=None):
    def talk(**request):
        if seen is not None:
            seen.update(request)
        reply = None if answer is None else Reply(topic=topic, answer=answer)
        return SimpleNamespace(stop_reason=stop, parsed_output=reply)

    return talk


def failing(error):
    def talk(**_):
        raise error

    return talk


def ask(demo, model, talk, question="What doesn't add up?", lang="en"):
    settings = Settings(database_url=demo[0].database_url, demo=True, ai=True)
    with TestClient(create_app(settings, model, talk), headers={"X-Milao": "1"}) as client:
        client.post("/api/sign-in", json={"email": "nadia@demo.milao", "password": DEMO_PASSWORD})
        reply = client.post("/api/ask", json={"question": question, "lang": lang})
        assert reply.status_code == 200
        return reply.json()


def test_claude_may_word_the_answer(demo, model):
    seen = {}
    answer = ask(demo, model, talk_saying("Start with the largest group.", seen=seen),
                 "what is wrong with 01712345678 and 8N7QK2LM4X?")  # fmt: skip
    assert (answer["by"], answer["text"]) == ("claude", "Start with the largest group.")
    assert answer["rows"]  # the numbers underneath still come from the records
    assert seen["model"] == "claude-opus-5-6" and seen["fallbacks"] == "default"
    sent = seen["messages"][0]["content"]
    assert "01712345678" not in sent and "8N7QK2LM4X" not in sent and "[hidden]" in sent


def test_nothing_private_is_ever_sent(desk):
    sheet = str(topics.fact_sheet(desk))
    session = desk.session
    private = {o.customer_phone for o in session.scalars(select(OrderRow))}
    private |= set(session.scalars(select(OrderRow.ref)))
    private |= set(session.scalars(select(PaymentRow.trx_id)))
    private |= {c.subject for c in session.scalars(select(CaseRow))}
    assert len(private) > 3000
    assert not [p for p in private if p and p in sheet]


@pytest.mark.parametrize(
    "talk",
    [
        talk_saying("You are missing ৳98,76,543.21."),  # a number from nowhere
        talk_saying("মোট ৯৮৭৬৫৪৩ টাকা মিলছে না।"),
        talk_saying("", stop="end_turn"),
        talk_saying("Half an answ", stop="max_tokens"),
        talk_saying(None, stop="refusal"),
        talk_saying(None, stop="schema_enforcement_failed"),
        failing(anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))),
        failing(
            anthropic.AuthenticationError(
                "no", response=httpx2.Response(401, request=httpx2.Request("POST", "https://x")),
                body=None,
            )
        ),
        failing(anthropic.AnthropicError("no key")),
    ],
)  # fmt: skip
def test_a_reply_that_cannot_be_trusted_is_not_shown(demo, model, talk):
    answer = ask(demo, model, talk)
    assert answer["by"] == "milao" and "doesn't add up" in answer["text"]


def test_questions_about_one_record_never_leave(demo, model):
    def talk(**_):
        raise AssertionError("this must stay here")

    assert ask(demo, model, talk, "show me case 1")["topic"] == "case"


def test_claude_is_off_unless_the_owner_switches_it_on(monkeypatch):
    from milao.config import get_settings

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    get_settings.cache_clear()
    assert get_settings().ai is False
    monkeypatch.setenv("MILAO_AI", "claude")
    get_settings.cache_clear()
    assert get_settings().ai is True
    get_settings.cache_clear()


def test_numbers_are_recognised_however_they_are_written():
    assert numbers("৳1,310.00 and ১৩১০") == numbers("1310")
    assert numbers("৳1,310.50") != numbers("1310")


def test_the_reasons_add_up_to_the_score(desk, model):
    """Exactly, not roughly: that is what makes them reasons."""
    features = [0.0, 0.9, 0.0, 1.0, 0.0, 1.0, 0.7, 2.1]
    parts = explain.clues(model, features)
    gap = model.logit(features) - model.logit(explain.stranger(model))
    assert sum(parts.values()) == pytest.approx(gap, abs=0.01)
    assert {name for names in explain.CLUES.values() for name in names} == set(FEATURES)
    no_trx_id = [0.0, 0.0, 1.0, 1.0, 0.0, 1.0, 0.7, 2.1]
    another_trx_id = [0.0, 0.1, 0.0, 1.0, 0.0, 1.0, 0.7, 2.1]
    assert explain.clues(model, no_trx_id)["trx_id"] == 0
    assert explain.clues(model, another_trx_id)["trx_id"] < 0 < parts["trx_id"]
    case = desk.session.scalars(select(CaseRow).where(CaseRow.kind == "needs_review")).first()
    why = explain.explain_candidates(desk.session, model, case.provider, case.evidence)
    assert set(why) == {c["trx_id"] for c in case.evidence["candidates"]}


def test_every_kind_of_case_has_a_message(desk):
    kinds = set()
    for case in desk.session.scalars(select(CaseRow)):
        draft = messages.draft(case, "Nodi Pay")
        kinds.add(case.kind)
        for lang in ("en", "bn"):
            assert "{" not in draft[lang] and len(draft[lang]) > 40
        order = case.evidence.get("order", {})
        assert not order.get("phone") or order["phone"] not in draft["en"]
    assert kinds == set(CASE_KINDS)


def test_expected_money(sessions, settings, model):
    from conftest import store

    from milao.domain import Deposit, Payment, SettlementLine, Snapshot

    today = NOW.astimezone(DHAKA).date()
    day = today.replace
    with sessions.begin() as session:
        store(session, Snapshot([], [
            Payment("nodipay", "A1", "payment", 100_000, NOW),  # due tomorrow, less 1.8%
            Payment("nodipay", "A2", "payment", 50_000, NOW.replace(day=10)),  # late
            Payment("nodipay", "A3", "payment", 30_000, NOW.replace(day=10)),  # done
            Payment("shapla", "B1", "payment", 20_000, NOW.replace(day=19)),  # noted, not banked
        ], [
            SettlementLine("nodipay", "N1", "A3", 30_000, 540, day(day=11)),
            SettlementLine("shapla", "S1", "B1", 20_000, 300, today),
        ], [Deposit("nodipay", "N1", 29_460, day(day=12))]))  # fmt: skip
        plan = insights.expected(session, settings, NOW)
        assert plan["days"][1]["providers"] == {"nodipay": 98_200, "shapla": 19_700}
        assert plan["late"] == {}  # nobody has looked yet
        run(session, settings, model, NOW, "Milao")
        late = insights.expected(session, settings, NOW)["late"]
        cases = session.scalars(select(CaseRow).where(CaseRow.kind == "not_settled")).all()
        assert late == {"nodipay": 50_000} == {c.provider: c.amount for c in cases}
        assert plan["total"] == 117_900


def test_unusual_days_stand_out_but_ordinary_ones_do_not():
    usual = [100, 110, 95, 105, 98, 102, 107, 99, 103, 101, 96, 104]
    assert insights._odd_days(usual) == [""] * 12
    assert insights._odd_days([*usual, 900])[-1] == "high"
    assert insights._odd_days([*usual, 5, 900])[-2:] == ["low", "high"]
    assert insights._odd_days([5, 900]) == ["", ""]  # too few days to say


def test_days_belong_to_dhaka(sessions):
    from conftest import store

    from milao.domain import Payment, Snapshot

    just_after_midnight = NOW.replace(hour=18, minute=30)  # 00:30 on the 21st in Dhaka
    with sessions.begin() as session:
        store(
            session,
            Snapshot([], [Payment("nodipay", "A", "payment", 5, just_after_midnight)], [], []),
        )
        days = insights.daily(session, just_after_midnight)
    assert (days[-1]["day"], days[-1]["amount"]) == ("2026-12-21", 5)


@pytest.mark.parametrize("lang", ["en", "bn"])
def test_the_excel_report(desk, lang):
    month = f"{desk.now.astimezone(DHAKA):%Y-%m}"
    book = load_workbook(io.BytesIO(excel.workbook(desk.session, desk.settings, month, lang)))
    assert len(book.sheetnames) == 4
    figures = reports.figures(desk.session, desk.settings, month)
    summary = book.worksheets[0]
    rows = {r[0]: r for r in summary.iter_rows(min_row=2, values_only=True)}
    for p in figures["providers"].values():
        assert rows[p["name"]][2] == p["received"] / 100
    assert summary["C5"].value == "=SUM(C2:C4)"
    entries = book.worksheets[3]
    debit = sum(c.value or 0 for c in entries["E"][1:-1])
    credit = sum(c.value or 0 for c in entries["F"][1:-1])
    assert debit == pytest.approx(credit) and debit > 0


def test_a_report_cannot_carry_a_formula(sessions, settings, model):
    from conftest import store

    from milao.domain import Order, Snapshot
    from milao.service import run

    with sessions.begin() as session:
        order = Order("=1+1", "nodipay", "manual", 5, "paid", NOW.replace(day=1), "", "FAKE000001")
        store(session, Snapshot([order], [], [], []))
        run(session, settings, model, NOW, "test")
        book = load_workbook(io.BytesIO(excel.workbook(session, settings, "2026-12", "en")))
    assert book["Cases"]["C2"].value == "'=1+1"


def test_reports_over_the_web(client, sign_in):
    viewer = sign_in("viewer")
    assert client.get("/api/report?month=2026-12", headers=viewer).json()["books"]["ok"]
    assert client.get("/api/report?month=2026-13", headers=viewer).status_code == 422
    file = client.get("/api/report.xlsx?month=2026-12&lang=bn", headers=viewer)
    assert file.content[:2] == b"PK"
    assert client.get("/api/insights", headers=viewer).json()["expected"]["total"] == 0


def test_reconciling_by_itself(database_url, model):
    import time

    from milao.db import RunRow

    settings = Settings(database_url=database_url, demo=True, run_every_minutes=60)
    app = create_app(settings, model)
    with TestClient(app):
        time.sleep(1.5)
        with app.state.sessions() as session:
            assert session.scalar(select(func.count()).select_from(RunRow)) == 1  # not due yet
    with app.state.sessions.begin() as session:
        session.query(RunRow).update({"as_of": NOW.replace(year=2025)})
    with TestClient(create_app(settings, model)) as client:
        for _ in range(40):
            time.sleep(0.25)
            with app.state.sessions() as session:
                runs = session.scalar(select(func.count()).select_from(RunRow))
            if runs == 2:
                break
        assert runs == 2 and client.get("/api/ready").status_code == 200
