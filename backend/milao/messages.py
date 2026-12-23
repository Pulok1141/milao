"""A ready-to-send message for each kind of case. Milao writes it; a person sends it."""

from datetime import date, datetime

from .db import CaseRow
from .domain import DHAKA
from .say import Say, bangla
from .words import taka

_MONTHS = (
    "জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন",
    "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর",
)  # fmt: skip


def _day(value: str) -> Say:
    d = date.fromisoformat(value) if len(value) == 10 else _moment(value).date()
    return Say(f"{d.day} {d:%B}", f"{bangla(d.day)} {_MONTHS[d.month - 1]}")


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(DHAKA)


def _both(en: str, bn: str, **values) -> Say:
    return Say(
        en.format(**values),
        bn.format(**{k: v.bn if isinstance(v, Say) else v for k, v in values.items()}),
    )


def _count(n: int) -> Say:
    return Say(str(n), bangla(n))


def draft(case: CaseRow, provider: str) -> dict | None:
    """Who to write to, and what to say. None when the case needs no message."""
    e, money = case.evidence, taka(case.amount)
    if case.kind == "fee_overcharge":
        s = e["settlement"]
        text = _both(
            "Hello,\n\nIn payout {batch} of {day}, the fee was {taken}. At our agreed rate it "
            "should have been {agreed}. {count} payments were charged too much, {money} in all.\n\n"
            "Please return {money} or explain the difference.\n\nThank you.",
            "আসসালামু আলাইকুম,\n\n{day} তারিখের পেআউট {batch}-এ ফি কাটা হয়েছে {taken}। আমাদের চুক্তি "
            "অনুযায়ী হওয়ার কথা {agreed}। {count}টি পেমেন্টে মোট {money} বেশি কাটা হয়েছে।\n\n"
            "অনুগ্রহ করে {money} ফেরত দিন, অথবা পার্থক্যের কারণ জানান।\n\nধন্যবাদ।",
            batch=s["batch"],
            day=_day(s["settled_on"]),
            taken=taka(s["fee"]),
            agreed=taka(e["agreed_fee"]),
            count=_count(e["overcharged_payments"]),
            money=money,
        )
    elif case.kind == "not_settled":
        text = _both(
            "Hello,\n\nPayment {trx} of {amount}, made on {day}, was due to be paid out to us on "
            "{due}. It has not arrived.\n\nPlease tell us when {money} will be sent.\n\nThank you.",
            "আসসালামু আলাইকুম,\n\n{day} তারিখের পেমেন্ট {trx} ({amount}) আমাদের পাওয়ার কথা ছিল {due} "
            "তারিখে। টাকাটি এখনও আসেনি।\n\n{money} কবে পাঠানো হবে, অনুগ্রহ করে জানান।\n\nধন্যবাদ।",
            trx=e["payment"]["trx_id"],
            amount=taka(e["payment"]["amount"]),
            day=_day(e["payment"]["at"]),
            due=_day(e["due_on"]),
            money=money,
        )
    elif case.kind == "payout_mismatch":
        s = e["settlement"]
        less = e["difference"] < 0
        text = _both(
            "Hello,\n\nYour note for payout {batch} says {net} was sent. Our bank received {got}, "
            + ("which is {money} less.\n\nPlease send the rest" if less else
               "which is {money} more.\n\nPlease tell us what the extra is for")
            + ".\n\nThank you.",
            "আসসালামু আলাইকুম,\n\nপেআউট {batch}-এর নোটে লেখা {net} পাঠানো হয়েছে। আমাদের ব্যাংকে এসেছে "
            "{got}, অর্থাৎ {money} "
            + ("কম।\n\nঅনুগ্রহ করে বাকি টাকা পাঠান।" if less else
               "বেশি।\n\nবাড়তি টাকা কিসের, অনুগ্রহ করে জানান।")
            + "\n\nধন্যবাদ।",
            batch=s["batch"],
            net=taka(s["net"]),
            got=taka(e["deposit"]["amount"]),
            money=money,
        )  # fmt: skip
    elif case.kind in ("claimed_no_payment", "trx_reused"):
        text = _both(
            "Hello,\n\nThank you for order {ref}. We could not find a payment of {money} for it. "
            "Please send us the TrxID exactly as it appears in the SMS, or a screenshot.\n\n"
            "We will send your order as soon as we find the payment.",
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের জন্য ধন্যবাদ। এই অর্ডারের {money} পেমেন্টটি আমরা খুঁজে "
            "পাইনি। SMS-এ যেভাবে আছে ঠিক সেভাবে TrxID, অথবা একটি স্ক্রিনশট পাঠান।\n\n"
            "পেমেন্ট পেলেই আপনার অর্ডার পাঠিয়ে দেব।",
            ref=case.subject,
            money=money,
        )
    elif case.kind == "needs_review":
        text = _both(
            "Hello,\n\nThank you for order {ref}. To confirm your payment of {money}, please send "
            "us the TrxID exactly as it appears in the SMS, and the time you paid.",
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের জন্য ধন্যবাদ। আপনার {money} পেমেন্ট নিশ্চিত করতে SMS-এ "
            "যেভাবে আছে ঠিক সেভাবে TrxID, আর কখন টাকা পাঠিয়েছেন সেটা জানান।",
            ref=case.subject,
            money=money,
        )
    elif case.kind == "duplicate_charge":
        text = _both(
            "Hello,\n\nYou paid twice for order {ref}. We are sending {money} back to you. "
            "Sorry for the trouble.",
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের টাকা দুইবার এসেছে। আমরা {money} ফেরত পাঠাচ্ছি। অসুবিধার জন্য দুঃখিত।",
            ref=e["order"]["ref"],
            money=money,
        )
    elif case.kind == "amount_mismatch":
        less = e["difference"] < 0
        text = _both(
            "Hello,\n\nOrder {ref} costs {price}. We received {paid}, which is {money} "
            + ("less. Please send the rest so we can deliver it." if less else
               "more. Tell us if you want it back or kept for your next order."),
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের দাম {price}। আমরা পেয়েছি {paid}, অর্থাৎ {money} "
            + ("কম। বাকি টাকা পাঠালেই ডেলিভারি দিয়ে দেব।" if less else
               "বেশি। টাকাটা ফেরত চান, নাকি পরের অর্ডারের জন্য রাখবেন, জানান।"),
            ref=case.subject,
            price=taka(e["order"]["amount"]),
            paid=taka(e["payment"]["amount"]),
            money=money,
        )  # fmt: skip
    elif case.kind == "refund_missing":
        text = _both(
            "Hello,\n\nWe promised you a refund for order {ref}. {money} of it was not sent. "
            "We are sending it now. Sorry for the delay.",
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের রিফান্ড দেওয়ার কথা ছিল। তার {money} পাঠানো হয়নি। "
            "এখনই পাঠাচ্ছি। দেরির জন্য দুঃখিত।",
            ref=case.subject,
            money=money,
        )
    elif case.kind == "paid_not_recorded":
        text = _both(
            "Hello,\n\nWe have received your payment of {money} for order {ref}. "
            "We are getting it ready to send.",
            "আসসালামু আলাইকুম,\n\n{ref} অর্ডারের {money} পেমেন্ট আমরা পেয়েছি। অর্ডারটি পাঠানোর ব্যবস্থা করছি।",
            ref=case.subject,
            money=money,
        )
    else:
        text = _both(
            "Hello,\n\nWe received {money} from you (TrxID {trx}) but could not find an order for "
            "it. Which order is it for? If you sent it by mistake, we will send it back.",
            "আসসালামু আলাইকুম,\n\nআপনার কাছ থেকে {money} এসেছে (TrxID {trx}), কিন্তু কোনো অর্ডার "
            "পাইনি। টাকাটি কোন অর্ডারের? ভুলে পাঠিয়ে থাকলে আমরা ফেরত দেব।",
            money=money,
            trx=case.subject,
        )
    to_provider = case.kind in ("fee_overcharge", "not_settled", "payout_mismatch")
    to = Say(provider, provider) if to_provider else Say("The customer", "ক্রেতা")
    return {"to": {"en": str(to), "bn": to.bn}, "en": str(text), "bn": text.bn}
