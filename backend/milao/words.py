"""Names for problems, decisions and money, in both languages, for text the server writes."""

from .domain import CASE_KINDS
from .money import format_taka
from .say import Say, bangla

KINDS: dict[str, Say] = {
    "needs_review": Say("Not sure which payment", "কোন পেমেন্ট, নিশ্চিত নয়"),
    "paid_not_recorded": Say("Paid, but order says unpaid", "টাকা এসেছে, অর্ডারে লেখা নেই"),
    "claimed_no_payment": Say("No payment found", "পেমেন্ট পাওয়া যায়নি"),
    "trx_reused": Say("TrxID used twice", "এক TrxID দুইবার"),
    "duplicate_charge": Say("Charged twice", "দুইবার টাকা কেটেছে"),
    "amount_mismatch": Say("Wrong amount paid", "টাকার অঙ্ক মেলেনি"),
    "fee_overcharge": Say("Fee too high", "ফি বেশি কেটেছে"),
    "not_settled": Say("Provider hasn't paid out", "প্রোভাইডার টাকা দেয়নি"),
    "payout_mismatch": Say("Bank deposit is off", "ব্যাংক জমা মেলেনি"),
    "refund_missing": Say("Refund never sent", "রিফান্ড যায়নি"),
    "orphan_payment": Say("Payment without an order", "অর্ডার ছাড়া পেমেন্ট"),
}
assert tuple(KINDS) == CASE_KINDS

STATUS: dict[str, Say] = {
    "open": Say("Open", "খোলা"),
    "pending": Say("Waiting for approval", "অনুমোদনের অপেক্ষায়"),
    "resolved": Say("Decided", "সিদ্ধান্ত হয়েছে"),
    "cleared": Say("Cleared by itself", "নিজে থেকেই মিটে গেছে"),
    "recovered": Say("Money recovered", "টাকা ফেরত এসেছে"),
}

ACCOUNTS: dict[str, Say] = {
    "bank": Say("Bank", "ব্যাংক"),
    "sales": Say("Sales", "বিক্রি"),
    "fees": Say("Provider fees", "প্রোভাইডারের ফি"),
    "refunds": Say("Refunds given", "দেওয়া রিফান্ড"),
    "refunds_due": Say("Refunds still to send", "যে রিফান্ড পাঠানো বাকি"),
    "unexplained": Say("Received, not yet explained", "এসেছে, এখনও হিসাব মেলেনি"),
}


def account_name(code: str, providers: dict[str, str]) -> Say:
    head, _, provider = code.partition(":")
    name = providers.get(provider, provider)
    if head == "owed":
        return Say(f"Owed by {name}", f"{name} দেবে")
    if head == "claims":
        return Say(f"Claimed from {name}", f"{name}-এর কাছে দাবি")
    return ACCOUNTS.get(code, Say(code, code))


def taka(paisa: int) -> Say:
    """৳1,310 or ৳1,310.50, with Bangla digits for Bangla readers."""
    text = format_taka(paisa).removesuffix(".00").replace("-", "−")
    text = f"−৳{text[1:]}" if text.startswith("−") else f"৳{text}"
    return Say(text, bangla(text))
