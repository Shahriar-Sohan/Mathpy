"""Original deterministic generation for FOUND-01A: fractions as equal parts.

One whole strip is split into ``denominator`` equal sections and exactly
``numerator`` of them are shaded. The learner reports the shaded fraction as
an exact ``numerator/denominator`` literal; the existing exact grader accepts
any equivalent fraction. The generated fraction is always proper
(``1 <= numerator < denominator``) but is deliberately not reduced: the
literal is the exact ``n/d`` authored by the generator.

Determinism: choices come from SHA-256 over domain-separated fields (never
``random``, never floats). The denominator is chosen first across the closed
range ``[min_denominator, max_denominator]``; the numerator is then chosen from
``1..denominator - 1`` using a second, independently domain-separated digest.
There is no external data, no I/O and no template/app/graph dispatch.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

MIN_DENOMINATOR = 2
MAX_DENOMINATOR = 12
MAX_SEED_CHARS = 128

_HASH_DOMAIN = "mathmentor.fraction_parts.v1"
_FIELD_SEPARATOR = "\x1f"


@dataclass(frozen=True)
class FractionParts:
    """One shaded-strip fraction question.

    ``answer_literal`` is the exact, unreduced ``"numerator/denominator"``
    literal. ``prompt`` is the original learner-facing wording for one whole
    strip split into equal sections.
    """

    numerator: int
    denominator: int
    answer_literal: str
    prompt: str


def _sha256_int(*fields: object) -> int:
    """Hash domain-separated fields into a non-negative integer."""
    payload = _FIELD_SEPARATOR.join([_HASH_DOMAIN, *(str(field) for field in fields)])
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest(), "big")


def _validate_seed(seed: object) -> str:
    if not isinstance(seed, str):
        raise ValueError(f"seed must be a string, not {type(seed).__name__}")
    if not seed:
        raise ValueError("seed must be a non-empty string")
    if len(seed) > MAX_SEED_CHARS:
        raise ValueError(f"seed must be at most {MAX_SEED_CHARS} characters")
    return seed


def _validate_integer(name: str, value: object) -> None:
    # bool is an int subclass; reject it explicitly rather than coercing it.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, not {type(value).__name__}")


def _validate_bounds(min_denominator: int, max_denominator: int) -> None:
    _validate_integer("min_denominator", min_denominator)
    _validate_integer("max_denominator", max_denominator)
    if min_denominator < MIN_DENOMINATOR:
        raise ValueError(f"min_denominator must be >= {MIN_DENOMINATOR}")
    if max_denominator > MAX_DENOMINATOR:
        raise ValueError(f"max_denominator must be <= {MAX_DENOMINATOR}")
    if min_denominator > max_denominator:
        raise ValueError("min_denominator must be <= max_denominator")


def generate_fraction_parts(
    seed: str,
    min_denominator: int,
    max_denominator: int,
) -> FractionParts:
    """Generate one deterministic shaded-strip fraction question.

    Args:
        seed: Non-empty string of at most 128 characters.
        min_denominator: Smallest allowed denominator, at least 2.
        max_denominator: Largest allowed denominator, at most 12.
    """
    seed = _validate_seed(seed)
    _validate_bounds(min_denominator, max_denominator)

    denominator_span = max_denominator - min_denominator + 1
    denominator = min_denominator + (
        _sha256_int("denominator", seed, min_denominator, max_denominator)
        % denominator_span
    )
    numerator = 1 + (
        _sha256_int("numerator", seed, denominator) % (denominator - 1)
    )

    prompt = (
        f"One whole strip is split into {denominator} equal sections, and "
        f"{numerator} of those sections are shaded. "
        "What fraction of the whole strip is shaded? "
        "Give the exact fraction; an equivalent fraction is accepted."
    )
    return FractionParts(
        numerator=numerator,
        denominator=denominator,
        answer_literal=f"{numerator}/{denominator}",
        prompt=prompt,
    )


__all__ = [
    "FractionParts",
    "MAX_DENOMINATOR",
    "MAX_SEED_CHARS",
    "MIN_DENOMINATOR",
    "generate_fraction_parts",
]
