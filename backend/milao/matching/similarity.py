"""How close is a hand-typed TrxID to a real one?"""

from functools import lru_cache

# Characters people mix up when copying an ID from an SMS or a screenshot.
_LOOKALIKES = {
    frozenset(p) for p in ("O0", "I1", "L1", "IL", "S5", "B8", "Z2", "G6", "OQ", "0Q", "UV")
}
_LOOKALIKE_COST = 0.3
_SKELETON = str.maketrans("OQILSBZGV", "00115826U")


def clean_trx(raw: str) -> str:
    return "".join(ch for ch in raw.upper() if ch.isascii() and ch.isalnum())


def skeleton(trx: str) -> str:
    """Collapse lookalikes, so O7I and 071 share an index key."""
    return trx.translate(_SKELETON)


@lru_cache(maxsize=200_000)
def trx_similarity(typed: str, real: str) -> float:
    """1.0 for identical, 0.0 for unrelated.

    Damerau-Levenshtein distance where swapping lookalikes costs less than
    swapping unrelated characters. A fragment of four or more characters that
    is the start or end of the real ID scores by how much of it was given.
    """
    if not typed or not real:
        return 0.0
    if typed == real:
        return 1.0
    if 4 <= len(typed) <= len(real) - 3 and (real.endswith(typed) or real.startswith(typed)):
        return 0.5 + 0.5 * len(typed) / len(real)

    prev2: list[float] = []
    prev = [float(j) for j in range(len(real) + 1)]
    for i, a in enumerate(typed, 1):
        row = [float(i)]
        for j, b in enumerate(real, 1):
            if a == b:
                swap = 0.0
            elif frozenset((a, b)) in _LOOKALIKES:
                swap = _LOOKALIKE_COST
            else:
                swap = 1.0
            best = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + swap)
            if i > 1 and j > 1 and a == real[j - 2] and typed[i - 2] == b:
                best = min(best, prev2[j - 2] + 1)
            row.append(best)
        prev2, prev = prev, row
    return max(0.0, 1 - prev[-1] / max(len(typed), len(real)))
