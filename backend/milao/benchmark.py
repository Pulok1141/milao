"""Train, calibrate, and measure against known answers.

Training, calibration and test data come from separate simulated shops that
share no seed, so no number below is measured on data the model has seen.
"""

import json
import time
from collections import defaultdict
from datetime import UTC, datetime

from .config import get_settings
from .domain import CASE_KINDS, Order, Payment, Snapshot
from .engine import reconcile
from .matching import BENCHMARK_PATH
from .matching.calibrate import THRESHOLDS, choose_threshold, fit
from .matching.matcher import AFTER, BEFORE, Model, build_pairs, propose
from .matching.similarity import clean_trx
from .simulator import LIVE_SALE, MESSY, NORMAL, Noise, Truth, simulate

TRAIN_SEEDS = range(100, 106)
CALIBRATION_SEEDS = range(200, 240)
TEST_SEEDS = range(1000, 1010)
SHOP_SIZE = 4000
TARGET_ERROR = 0.0005
END = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _shop(seed: int, noise: Noise = NORMAL) -> tuple[Snapshot, Truth]:
    return simulate(get_settings().contracts, SHOP_SIZE, 30, seed, noise, END)


def _manual(snap: Snapshot) -> tuple[list[Order], list[Payment]]:
    return (
        [o for o in snap.orders if o.channel == "manual"],
        [p for p in snap.payments if p.kind == "payment" and not p.order_ref],
    )


def _mixed(seed: int) -> Noise:
    """Half ordinary shops, half live-sale shops."""
    return LIVE_SALE if seed % 2 else NORMAL


def train() -> Model:
    pairs, labels = [], []
    for seed in TRAIN_SEEDS:
        snap, truth = _shop(seed, _mixed(seed))
        for pair in build_pairs(*_manual(snap)):
            pairs.append(pair)
            labels.append(truth.matches.get(pair.order.ref) == pair.payment.key)
    model = fit(pairs, labels)

    outcomes = []
    for seed in CALIBRATION_SEEDS:
        outcomes += _outcomes(model, *_shop(seed, _mixed(seed)))
    model.threshold, meta = choose_threshold(outcomes, TARGET_ERROR)
    strangers = [p.features for p, is_match in zip(pairs, labels, strict=True) if not is_match]
    model.meta = {
        "training_pairs": len(pairs),
        "calibration": meta,
        # The average wrong pair. explain.py measures every clue against it.
        "stranger": [
            round(sum(column) / len(strangers), 6) for column in zip(*strangers, strict=True)
        ],
    }
    return model


def _outcomes(model: Model, snap: Snapshot, truth: Truth) -> list[tuple[float, bool]]:
    orders, payments = _manual(snap)
    return [
        (p.confidence, truth.matches.get(p.order.ref) == p.payment.key)
        for p in propose(orders, build_pairs(orders, payments), model)
        if p.payment
    ]


def exact_only(orders: list[Order], payments: list[Payment]) -> dict[str, tuple]:
    """Baseline 1: a spreadsheet lookup on the TrxID as typed."""
    by_key = {p.key: p for p in payments}
    found, taken = {}, set()
    for o in sorted(orders, key=lambda o: o.created_at):
        key = (o.provider, o.claimed_trx.strip().upper())
        if key in by_key and key not in taken:
            found[o.ref] = key
            taken.add(key)
    return found


def rules(orders: list[Order], payments: list[Payment]) -> dict[str, tuple]:
    """Baseline 2: exact TrxID, then same amount and phone, then the nearest
    payment of the same amount. Common in reconciliation scripts."""
    found = exact_only(orders, payments)
    taken = set(found.values())
    by_amount: dict[tuple, list[Payment]] = defaultdict(list)
    for p in payments:
        by_amount[(p.provider, p.amount)].append(p)
    for same_phone in (True, False):
        for o in sorted(orders, key=lambda o: o.created_at):
            if o.ref in found or not (o.status == "paid" or clean_trx(o.claimed_trx)):
                continue
            near = [
                p
                for p in by_amount[(o.provider, o.amount)]
                if p.key not in taken
                and o.created_at - BEFORE <= p.occurred_at <= o.created_at + AFTER
                and (not same_phone or p.payer_phone == o.customer_phone)
            ]
            if near:
                best = min(near, key=lambda p: (abs(p.occurred_at - o.created_at), p.trx_id))
                found[o.ref] = best.key
                taken.add(best.key)
    return found


def _score(found: dict[str, tuple], truth: Truth, payments: list[Payment], tally: dict) -> None:
    amounts = {p.key: p.amount for p in payments}
    for ref, key in found.items():
        tally["accepted"] += 1
        if truth.matches.get(ref) != key:
            tally["wrong"] += 1
            tally["wrong_paisa"] += amounts[key]


def evaluate(model: Model, noise: Noise) -> dict:
    tallies: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    faults = {k: {"planted": 0, "found": 0, "referred": 0, "false": 0} for k in CASE_KINDS}
    outcomes, claims, reviews = [], 0, 0
    for seed in TEST_SEEDS:
        snap, truth = _shop(seed, noise)
        orders, payments = _manual(snap)
        real = {o.ref for o in orders if o.ref in truth.matches}
        claims += len(real)
        proposals = propose(orders, build_pairs(orders, payments), model)
        forced = {p.order.ref: p.payment.key for p in proposals if p.payment}
        sure = {
            p.order.ref: p.payment.key
            for p in proposals
            if p.payment and p.confidence >= model.threshold
        }
        outcomes += [
            (p.confidence, truth.matches.get(p.order.ref) == p.payment.key)
            for p in proposals
            if p.payment
        ]
        for name, found in (
            ("Exact TrxID only", exact_only(orders, payments)),
            ("Fixed rules", rules(orders, payments)),
            ("Milao, always deciding", forced),
            ("Milao, asking when unsure", sure),
        ):
            _score(found, truth, payments, tallies[name])

        result = reconcile(snap, get_settings().contracts, model, END)
        raised = {c.fingerprint for c in result.cases if c.kind != "needs_review"}
        in_review = {c.subject for c in result.cases if c.kind == "needs_review"}
        reviews += len(in_review)
        for print_ in truth.faults:
            kind, _, subject = print_.split(":")
            faults[kind]["planted"] += 1
            if print_ in raised:
                faults[kind]["found"] += 1
            elif subject in in_review:
                faults[kind]["referred"] += 1
        for print_ in raised - truth.faults:
            faults[print_.split(":")[0]]["false"] += 1

    methods = []
    for name, t in tallies.items():
        right = t["accepted"] - t["wrong"]
        methods.append(
            {
                "method": name,
                "matched_correctly": round(right / claims, 5),
                "wrong_share": round(t["wrong"] / t["accepted"], 5),
                "wrong_matches": t["wrong"],
                "wrong_paisa": t["wrong_paisa"],
            }
        )
    curve = []
    for threshold in THRESHOLDS:
        accepted = [ok for score, ok in outcomes if score >= threshold]
        if accepted:
            curve.append(
                {
                    "threshold": round(threshold, 5),
                    "automatic": round(sum(accepted) / claims, 5),
                    "wrong_share": round(accepted.count(False) / len(accepted), 6),
                }
            )
    del faults["needs_review"]
    return {
        "hand_typed_payments": claims,
        "sent_to_a_person": reviews,
        "methods": methods,
        "curve": curve,
        "faults": faults,
    }


def speed(model: Model, sizes=(1_000, 10_000, 100_000)) -> list[dict]:
    rows = []
    for size in sizes:
        snap, _ = simulate(get_settings().contracts, size, 30, 7, NORMAL, END)
        began = time.perf_counter()
        reconcile(snap, get_settings().contracts, model, END)
        rows.append({"orders": size, "seconds": round(time.perf_counter() - began, 2)})
    return rows


def run(model: Model) -> dict:
    report = {
        "shops": len(TEST_SEEDS),
        "orders_per_shop": SHOP_SIZE,
        "target_error": TARGET_ERROR,
        "threshold": model.threshold,
        "normal": evaluate(model, NORMAL),
        "live_sale": evaluate(model, LIVE_SALE),
        "messy": evaluate(model, MESSY),
        "speed": speed(model),
    }
    BENCHMARK_PATH.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    return report
