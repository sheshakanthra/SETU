import re

# OCR-confusable character classes. A substitution within a class is much
# cheaper than an arbitrary substitution — this is what lets "HT3224" match
# a watchlist entry read elsewhere as "HT322A", etc.
CONFUSION_CLASSES = [
    {"0", "O", "D", "Q"},
    {"8", "B"},
    {"1", "I", "L"},
    {"5", "S"},
    {"2", "Z"},
]

_CONFUSION_LOOKUP: dict[str, set[str]] = {}
for _cls in CONFUSION_CLASSES:
    for _ch in _cls:
        _CONFUSION_LOOKUP[_ch] = _cls

_CONFUSABLE_SUB_COST = 0.3
_PLATE_CLEAN_RE = re.compile(r"[^A-Z0-9]")


def normalize_plate(text: str) -> str:
    return _PLATE_CLEAN_RE.sub("", text.upper())


def _sub_cost(a: str, b: str) -> float:
    if a == b:
        return 0.0
    if b in _CONFUSION_LOOKUP.get(a, ()):
        return _CONFUSABLE_SUB_COST
    return 1.0


def weighted_edit_distance(a: str, b: str) -> float:
    """Levenshtein distance with cheap substitutions for OCR-confusable characters."""
    n, m = len(a), len(b)
    if n == 0:
        return float(m)
    if m == 0:
        return float(n)

    prev = [float(j) for j in range(m + 1)]
    for i in range(1, n + 1):
        curr = [float(i)] + [0.0] * m
        for j in range(1, m + 1):
            curr[j] = min(
                prev[j] + 1.0,                       # deletion
                curr[j - 1] + 1.0,                    # insertion
                prev[j - 1] + _sub_cost(a[i - 1], b[j - 1]),  # substitution
            )
        prev = curr
    return prev[m]


def similarity(a: str, b: str) -> float:
    """1.0 = identical, 0.0 = nothing in common. Inputs are normalized first."""
    a, b = normalize_plate(a), normalize_plate(b)
    if not a or not b:
        return 0.0
    dist = weighted_edit_distance(a, b)
    return max(0.0, 1.0 - dist / max(len(a), len(b)))


def best_match(plate: str, candidates: list[str], threshold: float = 0.75) -> tuple[str, float] | None:
    """Best-scoring candidate at or above threshold, or None. `candidates` are
    assumed already normalized; `plate` is normalized here."""
    plate_n = normalize_plate(plate)
    best_candidate: str | None = None
    best_score = 0.0
    for candidate in candidates:
        score = similarity(plate_n, candidate)
        if score > best_score:
            best_score = score
            best_candidate = candidate
    if best_candidate is not None and best_score >= threshold:
        return best_candidate, best_score
    return None
