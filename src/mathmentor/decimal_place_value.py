"""Original deterministic generation for FOUND-04A: tenths and hundredths conversion.

A fraction ``n/d`` with ``d`` in {10, 100} and ``1 <= n < d`` is chosen
deterministically from the caller's seed, and the learner reports the exact
decimal: a fixed-width one-place (tenths, e.g. ``0.5``) or two-place
(hundredths, e.g. ``0.07``) rendering built with integer and string
formatting only — never floats. Hundredths-scale numerators below 10 are
included so zero tenths (``0.07``) can appear, and hundredths-scale
numerators divisible by 10 give trailing zeros (``0.50``). No whole/integer
part is rendered: these are strictly proper fractions.

Determinism: every choice is an independent SHA-256 digest over
domain-separated fields, one labeled stage per choice (scale, numerator).
There is no ``random``, no float, no external data and no I/O.

This module is intentionally unwired: nothing here is wired into the graph,
content or checkpoints.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

MIN_NUMERATOR = 1
MAX_SEED_CHARS = 128

DENOMINATORS = (10, 100)

_HASH_DOMAIN = "mathmentor.decimal_place_value.v1"
_FIELD_SEPARATOR = "\x1f"


@dataclass(frozen=True)
class DecimalPlaceValueQuestion:
    """One tenths-and-hundredths conversion question.

    ``numerator`` and ``denominator`` are the fraction shown in the prompt:
    ``denominator`` is 10 or 100 and ``1 <= numerator < denominator``.
    ``decimal_text`` is the fixed-width decimal rendering (one place for
    tenths, two places for hundredths, e.g. ``"0.5"``, ``"0.07"``,
    ``"0.50"``), built with integer/string formatting only. ``answer_literal``
    is the exact decimal string the grader compares against — the same
    fixed-width rendering. ``prompt`` presents the fraction, asks for the
    decimal, and states that an equivalent exact fraction is accepted.
    """

    numerator: int
    denominator: int
    decimal_text: str
    answer_literal: str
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


def _draw_denominator(seed: str) -> int:
    return DENOMINATORS[_sha256_int("scale", seed) % len(DENOMINATORS)]


def _draw_numerator(seed: str, denominator: int) -> int:
    """A draw in [1, denominator - 1] (never 0 or the denominator itself)."""
    return MIN_NUMERATOR + _sha256_int("numerator", seed, denominator) % (denominator - 1)


def _render_decimal(numerator: int, denominator: int) -> str:
    """Fixed-width decimal rendering; integer and string formatting only."""
    if denominator == 10:
        return f"0.{numerator}"
    return f"0.{numerator:02d}"


def _prompt(numerator: int, denominator: int) -> str:
    return (
        f"Convert the fraction {numerator}/{denominator} to a decimal. "
        "Give the exact decimal. An equivalent exact fraction is also accepted, "
        "because the grader compares exact rational values."
    )


def generate_decimal_place_value(seed: str) -> DecimalPlaceValueQuestion:
    """Generate one deterministic tenths-and-hundredths conversion question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
    """
    seed = _validate_seed(seed)

    denominator = _draw_denominator(seed)
    numerator = _draw_numerator(seed, denominator)
    decimal_text = _render_decimal(numerator, denominator)

    return DecimalPlaceValueQuestion(
        numerator=numerator,
        denominator=denominator,
        decimal_text=decimal_text,
        answer_literal=decimal_text,
        prompt=_prompt(numerator, denominator),
    )


__all__ = [
    "DENOMINATORS",
    "DecimalPlaceValueQuestion",
    "MAX_SEED_CHARS",
    "MIN_NUMERATOR",
    "generate_decimal_place_value",
]
