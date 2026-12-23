"""Decide which payment belongs to which hand-typed claim, and how sure we are.

1. Candidates: look up only payments that share something with the order.
2. Score: a logistic model turns the evidence for each pair into log-odds.
3. Assign: choose the best one-to-one pairing across all competing pairs.
4. Confidence: how likely the pair is, including against the option "this order
   has no payment at all", times its lead over the closest rival. Two equally
   good answers have no lead, so a coin flip scores zero.

The caller compares the confidence with a calibrated threshold (calibrate.py).
"""

import json
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from ..domain import Order, Payment
from .similarity import clean_trx, skeleton, trx_similarity

MODEL_PATH = Path(__file__).with_name("model.json")

FEATURES = (
    "id_exact",  # typed TrxID equals the real one
    "id_similarity",  # 0 to 1, forgiving lookalike characters
    "id_missing",  # the customer gave no TrxID
    "amount_exact",
    "amount_gap",  # relative difference, capped at 1
    "phone_match",
    "hours_apart",  # log scale
    "amount_crowding",  # log of how many payments nearby have the same amount
)

BEFORE = timedelta(hours=6)  # customers often pay first and order after
AFTER = timedelta(hours=72)
MIN_LOGIT = -7.0  # weaker pairs cannot influence anything
# Propose a pair even at odds of about 1 to 55. Whether that is sure enough to
# act on is the threshold's job, not the assignment's.
UNMATCHED_COST = 4.0


@dataclass(slots=True)
class Model:
    weights: list[float]
    bias: float
    threshold: float = 1.01  # until calibrated, accept nothing
    meta: dict = field(default_factory=dict)

    def logit(self, features: list[float]) -> float:
        return self.bias + sum(w * f for w, f in zip(self.weights, features, strict=True))

    def save(self, path: Path = MODEL_PATH) -> None:
        data = {
            "features": list(FEATURES),
            "weights": self.weights,
            "bias": self.bias,
            "threshold": self.threshold,
            "meta": self.meta,
        }
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "Model":
        data = json.loads(path.read_text(encoding="utf-8"))
        if tuple(data["features"]) != FEATURES:
            raise ValueError("model.json was trained on different features; run `milao train`")
        return cls(data["weights"], data["bias"], data["threshold"], data["meta"])


@dataclass(slots=True)
class Pair:
    order: Order
    payment: Payment
    features: list[float]


@dataclass(slots=True)
class Proposal:
    order: Order
    payment: Payment | None
    confidence: float
    candidates: list[tuple[Payment, float]]  # best first, with each one's probability


def _when(payment: Payment) -> datetime:
    return payment.occurred_at


class PaymentIndex:
    """Payments grouped by every property worth looking up."""

    def __init__(self, payments: list[Payment]):
        self._by: dict[tuple, list[Payment]] = defaultdict(list)
        for p in payments:
            for key in {
                ("id", p.provider, skeleton(p.trx_id)),
                ("head", p.provider, skeleton(p.trx_id[:4])),
                ("tail", p.provider, skeleton(p.trx_id[-4:])),
                ("amount", p.provider, p.amount),
                ("phone", p.provider, p.payer_phone),
            }:
                self._by[key].append(p)
        for group in self._by.values():
            group.sort(key=_when)

    def _near(self, order: Order, *key) -> list[Payment]:
        group = self._by.get(key)
        if not group:
            return []
        first = bisect_left(group, order.created_at - BEFORE, key=_when)
        last = bisect_right(group, order.created_at + AFTER, key=_when)
        return group[first:last]

    def crowding(self, order: Order) -> int:
        """How many payments near this order have exactly its amount."""
        return len(self._near(order, "amount", order.provider, order.amount))

    def candidates(self, order: Order) -> list[Payment]:
        """Payments worth scoring."""
        typed = clean_trx(order.claimed_trx)
        found: dict[str, Payment] = {}
        strong = False
        if typed:
            # An ID found anywhere in time still matters: it may be an old one reused.
            for p in self._by.get(("id", order.provider, skeleton(typed)), ()):
                found[p.trx_id] = p
                strong = True
            for part in ("head", "tail"):
                piece = typed[:4] if part == "head" else typed[-4:]
                for p in self._near(order, part, order.provider, skeleton(piece)):
                    found[p.trx_id] = p
        if order.customer_phone:
            for p in self._near(order, "phone", order.provider, order.customer_phone):
                found[p.trx_id] = p
        if not strong:
            for p in self._near(order, "amount", order.provider, order.amount):
                found[p.trx_id] = p
        return [found[k] for k in sorted(found)]


def features_for(order: Order, payment: Payment, crowding: int) -> list[float]:
    typed = clean_trx(order.claimed_trx)
    similarity = trx_similarity(typed, payment.trx_id) if typed else 0.0
    hours = abs((payment.occurred_at - order.created_at).total_seconds()) / 3600
    return [
        float(similarity == 1.0),
        similarity,
        float(not typed),
        float(order.amount == payment.amount),
        min(1.0, abs(order.amount - payment.amount) / max(order.amount, 1)),
        float(bool(order.customer_phone) and order.customer_phone == payment.payer_phone),
        math.log1p(min(hours, 24 * 30)),
        math.log1p(crowding),
    ]


def build_pairs(
    orders: list[Order],
    payments: list[Payment],
    forbidden: frozenset[tuple[str, str]] = frozenset(),
    crowd: list[Payment] | None = None,
) -> list[Pair]:
    """`crowd` is every payment to count when judging how common an amount is.
    It matters when some of them are no longer available to match."""
    index = PaymentIndex(payments)
    crowd_index = PaymentIndex(crowd) if crowd is not None else index
    pairs = []
    for order in sorted(orders, key=lambda o: o.ref):
        crowding = crowd_index.crowding(order)
        for payment in index.candidates(order):
            if (order.ref, payment.trx_id) not in forbidden:
                pairs.append(Pair(order, payment, features_for(order, payment, crowding)))
    return pairs


def propose(orders: list[Order], pairs: list[Pair], model: Model) -> list[Proposal]:
    """One proposal per order. The same input in any order gives the same answer."""
    edges: dict[str, dict[tuple, tuple[Payment, float]]] = defaultdict(dict)
    rivals: dict[tuple, dict[str, float]] = defaultdict(dict)
    for pair in pairs:
        logit = model.logit(pair.features)
        if logit >= MIN_LOGIT:
            edges[pair.order.ref][pair.payment.key] = (pair.payment, logit)
            rivals[pair.payment.key][pair.order.ref] = logit

    chosen: dict[str, tuple] = {}
    for refs, keys in _components(edges, rivals):
        # The extra columns are each order's right to stay unmatched.
        cost = np.full((len(refs), len(keys) + len(refs)), 1e6)
        cost[:, len(keys) :] = UNMATCHED_COST
        column = {key: j for j, key in enumerate(keys)}
        for i, ref in enumerate(refs):
            for key, (_, logit) in edges[ref].items():
                cost[i, column[key]] = -logit
        for i, j in zip(*linear_sum_assignment(cost), strict=True):
            if j < len(keys):
                chosen[refs[i]] = keys[j]

    proposals = []
    for order in sorted(orders, key=lambda o: o.ref):
        mine = edges.get(order.ref, {})
        total = 1 + sum(math.exp(logit) for _, logit in mine.values())
        ranked = sorted(
            ((p, math.exp(logit) / total) for p, logit in mine.values()),
            key=lambda c: (-c[1], c[0].trx_id),
        )
        key = chosen.get(order.ref)
        if key is None:
            proposals.append(Proposal(order, None, 1 / total, ranked))
            continue
        payment, logit = mine[key]
        other_side = 1 + sum(math.exp(x) for x in rivals[key].values())
        likely = min(math.exp(logit) / total, math.exp(logit) / other_side)
        rival = max(
            [x for k, (_, x) in mine.items() if k != key]
            + [x for ref, x in rivals[key].items() if ref != order.ref],
            default=-math.inf,
        )
        lead = max(0.0, 1 - math.exp(rival - logit))
        confidence = likely * lead
        proposals.append(Proposal(order, payment, confidence, ranked))
    return proposals


def _components(edges, rivals):
    """Split the problem into groups of orders and payments that compete."""
    seen: set[str] = set()
    for start in sorted(edges):
        if start in seen:
            continue
        refs, keys, queue = [], set(), [start]
        seen.add(start)
        while queue:
            ref = queue.pop()
            refs.append(ref)
            for key in edges[ref]:
                if key not in keys:
                    keys.add(key)
                    for other in rivals[key]:
                        if other not in seen:
                            seen.add(other)
                            queue.append(other)
        yield sorted(refs), sorted(keys)
