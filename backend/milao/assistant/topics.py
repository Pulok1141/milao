"""What Milao can be asked, how it recognises the question, and how it answers."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import insights, ledger
from ..config import Settings
from ..db import CaseRow, OrderRow, PaymentRow, SettlementRow
from ..domain import local_day
from ..matching import BENCHMARK_PATH
from ..matching.similarity import clean_trx
from ..money import ascii_digits, format_taka
from ..say import Say, bangla
from ..words import KINDS, STATUS, taka

LIVE = ("open", "pending")
_MONTHS = (
    "জানু", "ফেব্রু", "মার্চ", "এপ্রিল", "মে", "জুন",
    "জুলাই", "আগস্ট", "সেপ্টে", "অক্টো", "নভে", "ডিসে",
)  # fmt: skip


@dataclass
class Row:
    name: Say
    amount: int | None = None
    count: int | None = None
    href: str = ""


@dataclass
class Answer:
    topic: str
    text: str
    rows: list[Row] = field(default_factory=list)
    href: str = ""
    by: str = "milao"


@dataclass
class Desk:
    """What an answer may look at."""

    session: Session
    settings: Settings
    now: datetime
    role: str


# Words that point to a topic, and how strongly. English, Bangla, and Bangla typed
# in English letters, because that is how people really type.
WORDS: dict[str, tuple[tuple[int, str], ...]] = {
    "first": (
        (
            4,
            r"should i|what (do|to) (i )?do|where (do|to) (i )?start|priorit"
            r"|most (urgent|important)",
        ),
        (4, r"কী কর(ব|বো)|কি কর(ব|বো)|কোনটা আগে|আগে কী|জরুরি|শুরু কর"),
        (4, r"ki korb|kon(ta)? age|age ki|joruri"),
        (2, r"\bfirst\b|আগে"),
    ),
    "problems": (
        (3, r"add up|missing|problem|mismatch|not match|unmatched|wrong|error"),
        (3, r"মেলে না|মেলেনি|মিলছে না|সমস্যা|গরমিল|কম পড়|হারিয়ে"),
        (3, r"mile na|milche na|somoss?a|shomoss?a|gormil"),
    ),
    "owed": (
        (3, r"\bowes?\b|\bowed\b|provider|hold(ing)? (my|our) money"),
        (3, r"পাওনা|প্রোভাইডার|আটকে|কত পাব|কাছে.*টাকা"),
        (3, r"paona|pawna|koto pab|atke"),
    ),
    "expected": (
        (3, r"\bwhen\b|arriv|coming|expect|forecast|next (few|week|seven|7)|tomorrow"),
        (3, r"কবে|আসবে|আগামী|সামনের"),
        (3, r"\bkobe\b|ash?be|agami"),
    ),
    "received": (
        (2, r"receiv|sales|sold|collect|earn|income|came in"),
        (2, r"বিক্রি|এসেছে|এলো|আয়|জমা হয়েছে|কত টাকা পেয়েছি"),
        (2, r"bikri|esheche|eseche|\bpeyechi"),
        (1, r"today|yesterday|this week|this month|আজ|গতকাল|সপ্তাহ|এ মাস|\baj\b|gotokal"),
    ),
    "fees": (
        (4, r"\bfees?\b|commission|overcharg"),
        (4, r"ফি(?!র)|কমিশন|চার্জ"),
        (4, r"\bfi\b|komishon"),
    ),
    "refunds": ((4, r"refund|money back|রিফান্ড|ফেরত|ferot"),),
    "approvals": ((4, r"approv|waiting|pending|sign[- ]?off|অনুমোদন|অপেক্ষায়|onumodon|opekkha"),),
    "unusual": (
        (4, r"unusual|strange|\bodd\b|spike|anomal|suspicious|অস্বাভাবিক|হঠাৎ|অদ্ভুত|oshabhabik|hothat"),
    ),
    "accuracy": ((4, r"accura|how often|reliab|trust|নির্ভুল|কতটা সঠিক|ভরসা|কতবার ভুল|bhorsha|nirbhul"),),
    "how": (
        (4, r"what is milao|who are you|how do(es)? (you|milao|it)|help|what can (i|you)"),
        (4, r"মিলাও কী|মিলাও কি|তুমি কে|আপনি কে|কীভাবে কাজ|কিভাবে কাজ|সাহায্য|কী জানতে"),
        (4, r"milao ki|kivabe|kibhabe|shahajjo"),
    ),
}

KIND_WORDS: dict[str, str] = {
    "duplicate_charge": r"charged twice|paid twice|double|duplicate|দুইবার টাকা|ডাবল|dui ?bar",
    "trx_reused": r"used twice|reused|same trx|একই trx",
    "not_settled": r"not paid out|late payout|hasn't paid|পেআউট আসেনি",
    "payout_mismatch": r"bank deposit|deposit is|ব্যাংক জমা",
    "orphan_payment": r"without an order|no order|অর্ডার ছাড়া",
    "paid_not_recorded": r"says unpaid|not recorded|marked unpaid",
    "claimed_no_payment": r"no payment|fake|didn't pay|did not pay|টাকা দেয়নি|ভুয়া|taka deyni",
    "amount_mismatch": r"wrong amount|paid less|paid more|কম দিয়েছে|বেশি দিয়েছে",
    "needs_review": r"not sure|unsure|নিশ্চিত নয়|নিশ্চিত না",
}


def understand(desk: Desk, question: str) -> tuple[str, str]:
    """The topic, and which case, record, kind or provider it is about."""
    text = ascii_digits(question).lower()
    if numbered := re.search(
        r"(?:\bcase|কেস|\bkes)\s*(?:no\.?|number|নম্বর|#)?\s*(\d{1,9})\b", text
    ):
        return "case", numbered[1]
    if record := _record_named(desk, question):
        return "find", record
    for kind, pattern in KIND_WORDS.items():
        if re.search(pattern, text):
            return "problems", kind
    scores = {
        topic: sum(weight for weight, pattern in patterns if re.search(pattern, text))
        for topic, patterns in WORDS.items()
    }
    provider = next(
        (
            code
            for code, c in desk.settings.contracts.items()
            if code in text or any(w in text for w in c.name.lower().split() if len(w) > 4)
        ),
        "",
    )
    if provider and scores["owed"] >= max(scores.values()) - 1:
        return "owed", provider
    best = max(scores, key=lambda topic: scores[topic])
    if not scores[best]:
        return ("owed", provider) if provider else ("unknown", "")
    return best, provider if best in ("owed", "fees") else ""


def _record_named(desk: Desk, question: str) -> str:
    """An order number or TrxID in the question, if we really have one like it."""
    for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9-]{3,}", ascii_digits(question)):
        if not any(ch.isdigit() for ch in word):
            continue
        for column, value in (
            (OrderRow.ref, word),
            (OrderRow.ref, word.upper()),
            (PaymentRow.trx_id, clean_trx(word)),
            (CaseRow.subject, word.upper()),
        ):
            if desk.session.scalar(select(column).where(column == value).limit(1)):
                return value
    return ""


def answer(desk: Desk, topic: str, subject: str) -> Answer:
    return ANSWERS[topic](desk, subject)


def _n(n: int) -> Say:
    return Say(f"{n:,}", bangla(f"{n:,}"))


def _live_kinds(desk: Desk) -> dict[str, tuple[int, int]]:
    query = (
        select(CaseRow.kind, func.count(), func.sum(CaseRow.amount))
        .where(CaseRow.status.in_(LIVE))
        .group_by(CaseRow.kind)
    )
    found = {kind: (count, int(amount)) for kind, count, amount in desk.session.execute(query)}
    return {kind: found[kind] for kind in KINDS if kind in found}


def _problems(desk: Desk, kind: str) -> Answer:
    live = _live_kinds(desk)
    if kind:
        count, amount = live.get(kind, (0, 0))
        name = KINDS[kind]
        if not count:
            text = Say(f"No open case of “{name}”.", f"“{name.bn}” ধরনের কোনো খোলা কেস নেই।")
        else:
            text = Say(
                f"{_n(count)} open {'case' if count == 1 else 'cases'} of “{name}”, "
                f"{taka(amount)} in all.",
                f"“{name.bn}” ধরনের {_n(count).bn}টি খোলা কেস আছে, মোট {taka(amount).bn}।",
            )
        return Answer("problems", text, href=f"/cases?kind={kind}")
    if not live:
        return Answer("problems", Say("Everything adds up.", "সব হিসাব মিলেছে।"))
    count = sum(c for c, _ in live.values())
    amount = sum(a for _, a in live.values())
    worst = max(live, key=lambda k: live[k][1])
    text = Say(
        f"{taka(amount)} doesn't add up, across {_n(count)} cases. "
        f"The largest part is “{KINDS[worst]}”, {taka(live[worst][1])}.",
        f"{_n(count).bn}টি কেসে মোট {taka(amount).bn} মিলছে না। "
        f"সবচেয়ে বড় অংশ “{KINDS[worst].bn}”, {taka(live[worst][1]).bn}।",
    )
    rows = [Row(KINDS[k], a, c, f"/cases?kind={k}") for k, (c, a) in live.items()]
    rows.sort(key=lambda r: -(r.amount or 0))
    return Answer("problems", text, rows[:6], "/cases")


def _first(desk: Desk, _: str) -> Answer:
    """Customers who are waiting come first, then the largest money, then the rest."""
    live = _live_kinds(desk)
    if not live:
        return Answer(
            "first", Say("Nothing is waiting. Everything adds up.", "কিছুই বাকি নেই। সব মিলেছে।")
        )
    steps: list[tuple[Say, Row]] = []
    pending = desk.session.scalar(
        select(func.count()).select_from(CaseRow).where(CaseRow.status == "pending")
    )
    if pending and desk.role in ("approver", "owner"):
        steps.append(
            (
                Say("approve what is waiting for you", "আপনার অনুমোদনের অপেক্ষায় থাকা কাজ সারুন"),
                Row(STATUS["pending"], None, pending, "/cases?status=pending"),
            )
        )
    if "paid_not_recorded" in live:
        count, amount = live["paid_not_recorded"]
        steps.append(
            (
                Say("release orders that are already paid", "যেসব অর্ডারের টাকা এসে গেছে সেগুলো ছাড়ুন"),
                Row(KINDS["paid_not_recorded"], amount, count, "/cases?kind=paid_not_recorded"),
            )
        )
    providers = {
        k: live[k] for k in ("not_settled", "payout_mismatch", "fee_overcharge") if k in live
    }
    if providers:
        worst = max(providers, key=lambda k: providers[k][1])
        count, amount = providers[worst]
        steps.append(
            (
                Say("claim what providers owe you", "প্রোভাইডারের কাছে আপনার টাকা দাবি করুন"),
                Row(KINDS[worst], amount, count, f"/cases?kind={worst}"),
            )
        )
    if "needs_review" in live:
        count, amount = live["needs_review"]
        steps.append(
            (
                Say(
                    "choose the payments Milao wasn't sure about",
                    "যেগুলোতে মিলাও নিশ্চিত নয় সেগুলো বেছে দিন",
                ),
                Row(KINDS["needs_review"], amount, count, "/cases?kind=needs_review"),
            )
        )
    if not steps:
        kind = max(live, key=lambda k: live[k][1])
        count, amount = live[kind]
        steps.append(
            (
                Say("open the largest group", "সবচেয়ে বড় ভাগটি খুলুন"),
                Row(KINDS[kind], amount, count, f"/cases?kind={kind}"),
            )
        )
    en = "First, " + "; then ".join(s for s, _ in steps) + "."
    bn = "প্রথমে " + "; তারপর ".join(s.bn for s, _ in steps) + "।"
    return Answer("first", Say(en, bn), [row for _, row in steps], "/cases")


def _owed(desk: Desk, provider: str) -> Answer:
    totals = ledger.balances(desk.session)
    contracts = desk.settings.contracts
    owed = {code: totals.get(ledger.owed(code), 0) for code in contracts}
    claimed = {code: totals.get(ledger.claims(code), 0) for code in contracts}
    if provider:
        name = contracts[provider].name
        en = f"{name} still has {taka(owed[provider])} of yours."
        bn = f"{name}-এর কাছে এখনও আপনার {taka(owed[provider]).bn} আছে।"
        if claimed[provider]:
            en += f" You have also claimed {taka(claimed[provider])} back from it."
            bn += f" এছাড়া আপনি {taka(claimed[provider]).bn} ফেরত দাবি করেছেন।"
        return Answer("owed", Say(en, bn), href=f"/cases?provider={provider}")
    total = sum(owed.values())
    text = Say(
        f"Providers still have {taka(total)} of yours.",
        f"প্রোভাইডারদের কাছে এখনও আপনার {taka(total).bn} আছে।",
    )
    rows = [Row(Say(contracts[c].name, contracts[c].name), a) for c, a in owed.items()]
    return Answer("owed", text, rows, "/")


def _expected(desk: Desk, _: str) -> Answer:
    plan = insights.expected(desk.session, desk.settings, desk.now)
    late = sum(plan["late"].values())
    en = f"{taka(plan['total'])} should reach your bank in the next {insights.DAYS_AHEAD} days."
    bn = f"আগামী {bangla(insights.DAYS_AHEAD)} দিনে আপনার ব্যাংকে {taka(plan['total']).bn} আসার কথা।"
    if late:
        en += f" Another {taka(late)} is already late."
        bn += f" আরও {taka(late).bn} আসতে দেরি হচ্ছে।"
    rows = [
        Row(_day(datetime.fromisoformat(d["day"])), sum(d["providers"].values()))
        for d in plan["days"]
        if d["providers"]
    ]
    return Answer("expected", Say(en, bn), rows, "/")


def _day(d) -> Say:
    return Say(f"{d.day} {d:%b}", f"{bangla(d.day)} {_MONTHS[d.month - 1]}")


def _received(desk: Desk, _: str) -> Answer:
    days = insights.daily(desk.session, desk.now)
    amounts = [d["amount"] for d in days]
    today, yesterday, week, month = amounts[-1], amounts[-2], sum(amounts[-7:]), sum(amounts)
    text = Say(
        f"{taka(today)} came in today, and {taka(week)} in the last 7 days.",
        f"আজ এসেছে {taka(today).bn}, আর গত ৭ দিনে {taka(week).bn}।",
    )
    rows = [
        Row(Say("Today", "আজ"), today),
        Row(Say("Yesterday", "গতকাল"), yesterday),
        Row(Say("Last 7 days", "গত ৭ দিন"), week),
        Row(Say("Last 30 days", "গত ৩০ দিন"), month),
    ]
    return Answer("received", text, rows, "/")


def _fees(desk: Desk, _: str) -> Answer:
    since = local_day(desk.now) - timedelta(days=30)
    query = (
        select(SettlementRow.provider, func.sum(SettlementRow.fee))
        .where(SettlementRow.settled_on >= since)
        .group_by(SettlementRow.provider)
    )
    fees = {code: int(fee) for code, fee in desk.session.execute(query)}
    count, extra = _live_kinds(desk).get("fee_overcharge", (0, 0))
    en = f"Providers took {taka(sum(fees.values()))} in fees over the last 30 days."
    bn = f"গত ৩০ দিনে প্রোভাইডাররা ফি নিয়েছে {taka(sum(fees.values())).bn}।"
    if count:
        en += f" {taka(extra)} of open cases are fees above the agreed rate."
        bn += f" এর মধ্যে চুক্তির চেয়ে বেশি কাটা {taka(extra).bn} এখনও মেটেনি।"
    contracts = desk.settings.contracts
    rows = [
        Row(Say(contracts[c].name, contracts[c].name), f) for c, f in fees.items() if c in contracts
    ]
    return Answer("fees", Say(en, bn), rows, "/cases?kind=fee_overcharge")


def _refunds(desk: Desk, _: str) -> Answer:
    totals = ledger.balances(desk.session)
    given, due = totals.get(ledger.REFUNDS, 0), -totals.get(ledger.REFUNDS_DUE, 0)
    count, amount = _live_kinds(desk).get("refund_missing", (0, 0))
    text = Say(
        f"{taka(given)} has been refunded. {taka(due)} more is promised, and "
        f"{_n(count)} promised {'refund was' if count == 1 else 'refunds were'} never sent.",
        f"{taka(given).bn} রিফান্ড হয়েছে। আরও {taka(due).bn} দেওয়ার কথা, আর "
        f"{_n(count).bn}টি রিফান্ড কথা দিয়েও পাঠানো হয়নি।",
    )
    rows = [Row(KINDS["refund_missing"], amount, count, "/cases?kind=refund_missing")]
    return Answer("refunds", text, rows if count else [], "/cases?kind=refund_missing")


def _approvals(desk: Desk, _: str) -> Answer:
    waiting = desk.session.scalars(
        select(CaseRow).where(CaseRow.status == "pending").order_by(CaseRow.amount.desc())
    ).all()
    if not waiting:
        return Answer(
            "approvals", Say("Nothing is waiting for approval.", "অনুমোদনের অপেক্ষায় কিছু নেই।")
        )
    total = sum(c.amount for c in waiting)
    n = len(waiting)
    text = Say(
        f"{_n(n)} {'decision is' if n == 1 else 'decisions are'} waiting for approval, "
        f"{taka(total)} in all.",
        f"{_n(n).bn}টি সিদ্ধান্ত অনুমোদনের অপেক্ষায়, মোট {taka(total).bn}।",
    )
    rows = [
        Row(KINDS[c.kind], c.amount, None, f"/cases/{c.id}?status=pending") for c in waiting[:5]
    ]
    return Answer("approvals", text, rows, "/cases?status=pending")


def _unusual(desk: Desk, _: str) -> Answer:
    odd = [d for d in insights.daily(desk.session, desk.now) if d["odd"]]
    if not odd:
        text = Say(
            "No day in the last 30 stands out from the others.",
            "গত ৩০ দিনে কোনো দিনই অন্যগুলোর চেয়ে আলাদা নয়।",
        )
        return Answer("unusual", text, href="/")
    n = len(odd)
    text = Say(
        f"{_n(n)} {'day stands' if n == 1 else 'days stand'} out in the last 30, "
        "for the money received.",
        f"গত ৩০ দিনের মধ্যে {_n(n).bn}টি দিনে টাকা আসা অন্য দিনের চেয়ে আলাদা।",
    )
    rows = [
        Row(_day(datetime.fromisoformat(d["day"])), d["amount"], d["payments"]) for d in odd[-6:]
    ]
    return Answer("unusual", text, rows, "/")


def _accuracy(desk: Desk, _: str) -> Answer:
    report = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))["live_sale"]
    ours = report["methods"][-1]
    claims = report["hand_typed_payments"]
    text = Say(
        f"In tests on invented live-sale shops, {_n(ours['wrong_matches'])} matches were wrong out "
        f"of {_n(claims)} hand-typed payments. Real shops will differ.",
        f"বানানো লাইভ-সেল দোকানের পরীক্ষায় হাতে লেখা {_n(claims).bn}টি পেমেন্টের মধ্যে "
        f"{_n(ours['wrong_matches']).bn}টি ভুল মিলেছে। আসল দোকানে ফল আলাদা হবে।",
    )
    return Answer("accuracy", text, href="/accuracy")


def _how(desk: Desk, _: str) -> Answer:
    text = Say(
        "I compare your orders, your wallet payments and your bank deposits. When a payment "
        "clearly fits an order I match it; when I'm not sure, I ask you. Ask me what doesn't add "
        "up, what to do first, who owes you money, or when it will arrive.",
        "আমি আপনার অর্ডার, ওয়ালেটের পেমেন্ট আর ব্যাংকের জমা মিলিয়ে দেখি। পেমেন্ট পরিষ্কার মিললে আমি "
        "মিলিয়ে দিই; নিশ্চিত না হলে আপনাকে জিজ্ঞেস করি। জানতে চান কী মিলছে না, আগে কী করবেন, কার কাছে "
        "টাকা পাওনা, বা কবে আসবে।",
    )
    return Answer("how", text)


def _unknown(desk: Desk, _: str) -> Answer:
    text = Say(
        "I can't answer that from your records. Try asking what doesn't add up, what to do first, "
        "who owes you money, or type an order number or TrxID.",
        "আপনার রেকর্ড থেকে এর উত্তর দিতে পারছি না। জিজ্ঞেস করুন কী মিলছে না, আগে কী করবেন, কার কাছে টাকা "
        "পাওনা, অথবা একটি অর্ডার নম্বর বা TrxID লিখুন।",
    )
    return Answer("unknown", text)


def _case(desk: Desk, number: str) -> Answer:
    case = desk.session.get(CaseRow, int(number))
    if not case:
        text = Say(f"There is no case {number}.", f"{bangla(number)} নম্বর কোনো কেস নেই।")
        return Answer("case", text, href="/cases")
    name, state = KINDS[case.kind], STATUS[case.status]
    text = Say(
        f"Case {case.id} is “{name}”, about {case.subject}, for {taka(case.amount)}. "
        f"Its status: {state.lower()}.",
        f"কেস {bangla(case.id)}: “{name.bn}”, {case.subject} নিয়ে, {taka(case.amount).bn}। "
        f"অবস্থা: {state.bn}।",
    )
    return Answer("case", text, href=f"/cases/{case.id}?status={_tab(case)}")


def _tab(case: CaseRow) -> str:
    return case.status if case.status in LIVE else "closed"


def _find(desk: Desk, record: str) -> Answer:
    about = (CaseRow.subject == record) | (CaseRow.subject == clean_trx(record))
    cases = desk.session.scalars(select(CaseRow).where(about).order_by(CaseRow.id.desc())).all()
    order = desk.session.get(OrderRow, record)
    payment = desk.session.scalars(
        select(PaymentRow).where(PaymentRow.trx_id == clean_trx(record))
    ).first()
    if order:
        paid = Say("paid", "পরিশোধিত") if order.status == "paid" else Say("unpaid", "বাকি")
        en = f"Order {record} is for {taka(order.amount)} and is marked {paid}."
        bn = f"অর্ডার {record}: {taka(order.amount).bn}, লেখা আছে “{paid.bn}”।"
    elif payment:
        en = f"Payment {record} of {taka(payment.amount)} arrived on {_day(payment.occurred_at)}."
        bn = f"পেমেন্ট {record}: {taka(payment.amount).bn}, এসেছে {_day(payment.occurred_at).bn}।"
    else:
        en, bn = f"{record} has a case.", f"{record} নিয়ে একটি কেস আছে।"
    if not cases:
        en += " No problem was found with it."
        bn += " এতে কোনো সমস্যা পাওয়া যায়নি।"
    rows = [
        Row(KINDS[c.kind], c.amount, None, f"/cases/{c.id}?status={_tab(c)}") for c in cases[:5]
    ]
    return Answer("find", Say(en, bn), rows)


ANSWERS = {
    "first": _first,
    "problems": _problems,
    "owed": _owed,
    "expected": _expected,
    "received": _received,
    "fees": _fees,
    "refunds": _refunds,
    "approvals": _approvals,
    "unusual": _unusual,
    "accuracy": _accuracy,
    "how": _how,
    "unknown": _unknown,
    "case": _case,
    "find": _find,
}
GENERAL = tuple(topic for topic in ANSWERS if topic not in ("case", "find"))


def fact_sheet(desk: Desk) -> dict:
    """Totals only: no names, phone numbers, order numbers, TrxIDs or case numbers."""
    sheet = {}
    for topic in GENERAL:
        if topic == "unknown":
            continue
        found = answer(desk, topic, "")
        sheet[topic] = {
            "says": str(found.text),
            "says_in_bangla": found.text.bn,
            "rows": [
                {"name": str(r.name), "name_in_bangla": r.name.bn}
                | ({"taka": format_taka(r.amount)} if r.amount is not None else {})
                | ({"count": r.count} if r.count is not None else {})
                for r in found.rows
            ],
        }
    return sheet
