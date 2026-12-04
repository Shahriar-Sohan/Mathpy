"""Original deterministic generation for FOUND-03A: signed-number order.

Two distinct signed integers in [-20, 20] are shown in the prompt, and the
learner reports which of the two readings is smaller — the answer is rendered
as a canonical signed integer literal (including zero). The selected smaller
value is defined as the true numeric minimum of the two readings, so a
negative reading is always smaller than zero and a more negative reading is
always smaller than a closer-to-zero one.

Four seeded case families alternate by digest so every shape of comparison is
exercised: two negatives (varied absolute magnitudes), a negative and a
positive, zero paired with a positive, and zero paired with a negative. The
left/right assignment is balanced by an independent digest bit; every choice
is an independent SHA-256 digest over domain-separated fields, one labeled
stage per choice. There is no ``random``, no float, no external data and no
I/O.

This module is intentionally unwired: nothing here is wired into the graph,
content or checkpoints.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

MIN_VALUE = -20
MAX_VALUE = 20
MAX_SEED_CHARS = 128

_HASH_DOMAIN = "mathmentor.signed_number_order.v1"
_FIELD_SEPARATOR = "\x1f"

# Case stages, kept as a module constant so the order is auditable.
CASE_TWO_NEGATIVES = 0
CASE_MIXED = 1
CASE_ZERO_POSITIVE = 2
CASE_ZERO_NEGATIVE = 3
CASE_STAGE_COUNT = 4

_CASE_TWO_NEGATIVES = "two_negatives"
_CASE_MIXED = "mixed"
_CASE_ZERO_POSITIVE = "zero_positive"
_CASE_ZERO_NEGATIVE = "zero_negative"


@dataclass(frozen=True)
class SignedNumberOrderQuestion:
    """One signed-number order question.

    ``left`` and ``right`` are the two distinct readings shown in the prompt
    (both in [-20, 20]). ``smaller_literal`` is the exact smaller value as a
    canonical integer string: the numeric minimum of the two readings, with
    a leading ``-`` for negatives and ``0`` for the zero reading. ``prompt``
    asks which of the two readings is smaller and answers as a signed
    integer.
    """

    left: int
    right: int
    smaller_literal: str
    prompt: str


def _sha256_int(*fields: object) -> int:
    """Hash domain-separated fields into a non-negative integer."""
    payload = _FIELD_SEPARATOR.join([_HASH_DOMAIN, *(str(field) for field in fields)])
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest(), "big")


def _validate_seed(seed: object) -> str:
    # Same UTF-8 bounded nonempty policy as the place-value generator,
    # re-stated locally (no private import from that module).
    if not isinstance(seed, str):
        raise ValueError(f"seed must be a string, not {type(seed).__name__}")
    if not seed:
        raise ValueError("seed must be a non-empty string")
    if len(seed) > MAX_SEED_CHARS:
        raise ValueError(f"seed must be at most {MAX_SEED_CHARS} characters")
    try:
        seed.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("seed must be a valid UTF-8 string") from exc
    return seed


def _magnitude(*fields: object) -> int:
    """Distinct-independent draw of a magnitude in [1, 20]."""
    return 1 + _sha256_int(*fields) % 20


def _magnitude_pair(seed: str) -> tuple[int, int]:
    """Two distinct magnitudes in [1, 20].

    The second magnitude is forced distinct from the first, keeping the draw
    deterministic without any rejection sampling.
    """
    first = _magnitude("magnitude", seed, _CASE_TWO_NEGATIVES)
    second = _magnitude("magnitude", seed, _CASE_TWO_NEGATIVES, "second")
    if second == first:
        second = (second % 20) + 1
    return first, second


def _draw_readings(seed: str, case: int) -> tuple[int, int]:
    """Return the two unordered readings for the selected case stage."""
    if case == CASE_TWO_NEGATIVES:
        first, second = _magnitude_pair(seed)
        return -first, -second
    if case == CASE_MIXED:
        negative = -_magnitude("magnitude", seed, _CASE_MIXED)
        positive = _magnitude("magnitude", seed, _CASE_MIXED, "positive")
        return negative, positive
    if case == CASE_ZERO_POSITIVE:
        positive = _magnitude("magnitude", seed, _CASE_ZERO_POSITIVE)
        return 0, positive
    # CASE_ZERO_NEGATIVE
    negative = -_magnitude("magnitude", seed, _CASE_ZERO_NEGATIVE)
    return 0, negative


def _prompt(left: int, right: int) -> str:
    return (
        f"Two readings are shown: {left} and {right}. "
        "Which of the two readings is smaller? "
        "Give the smaller number as a signed integer (including zero)."
    )


def generate_signed_number_order(seed: str) -> SignedNumberOrderQuestion:
    """Generate one deterministic signed-number order question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
    """
    seed = _validate_seed(seed)

    case = _sha256_int("case", seed) % CASE_STAGE_COUNT
    first, second = _draw_readings(seed, case)

    # Independent digest bit balances which reading sits on the left.
    swap = _sha256_int("swap", seed) % 2
    if swap:
        left, right = second, first
    else:
        left, right = first, second

    smaller = min(left, right)
    prompt = _prompt(left, right)
    return SignedNumberOrderQuestion(
        left=left,
        right=right,
        smaller_literal=str(smaller),
        prompt=prompt,
    )


__all__ = [
    "CASE_MIXED",
    "CASE_STAGE_COUNT",
    "CASE_TWO_NEGATIVES",
    "CASE_ZERO_NEGATIVE",
    "CASE_ZERO_POSITIVE",
    "MAX_VALUE",
    "MAX_SEED_CHARS",
    "MIN_VALUE",
    "SignedNumberOrderQuestion",
    "generate_signed_number_order",
]
