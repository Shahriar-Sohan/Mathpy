"""Original deterministic generation for FOUND-02A: place value.

A whole number with between 2 and 4 digits is chosen with no leading zero,
then one of the places that number actually has (ones, tens, hundreds,
thousands) is selected. The learner reports the value the digit in that place
contributes — ``digit * multiplier`` — not the digit itself; a zero digit
contributes exactly zero.

Determinism: every choice is an independent SHA-256 digest over
domain-separated fields, one labeled stage per choice (digit count, number,
place). There is no ``random``, no float, no external data and no I/O.

FOUND-02D adds ``generate_place_value_scenario``: the exact generator's
question, drawn from a stage-tagged digest of the caller's seed, with only the
prompt replaced by original transfer (robot-parts inventory log) or
confirmation (decimal counter display) wording. The scenario helper stays
behind the inactive place-value skill; nothing here is wired into the graph,
content or checkpoints.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from typing import Literal

MIN_DIGITS = 2
MAX_DIGITS = 4
MAX_SEED_CHARS = 128

PLACE_NAMES = ("ones", "tens", "hundreds", "thousands")
PLACE_MULTIPLIERS = (1, 10, 100, 1000)

_HASH_DOMAIN = "mathmentor.place_value.v1"
_FIELD_SEPARATOR = "\x1f"
_SCENARIO_HASH_DOMAIN = "mathmentor.place_value.scenario.v1"

SCENARIO_STAGES = ("transfer", "confirmation")


@dataclass(frozen=True)
class PlaceValueQuestion:
    """One place-value question.

    ``number`` is the whole number shown in the prompt. ``place`` is the
    selected place name, ``digit`` is the digit in that place, and
    ``answer_literal`` is the exact contribution ``digit * multiplier`` as a
    canonical integer string. ``prompt`` asks what value the digit in the
    selected place contributes — not which digit it is.
    """

    number: int
    place: str
    digit: int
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
    try:
        seed.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("seed must be a valid UTF-8 string") from exc
    return seed


def _validate_integer(name: str, value: object) -> None:
    # bool is an int subclass; reject it explicitly rather than coercing it.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, not {type(value).__name__}")


def _validate_bounds(min_digits: int, max_digits: int) -> None:
    _validate_integer("min_digits", min_digits)
    _validate_integer("max_digits", max_digits)
    if min_digits < MIN_DIGITS:
        raise ValueError(f"min_digits must be >= {MIN_DIGITS}")
    if max_digits > MAX_DIGITS:
        raise ValueError(f"max_digits must be <= {MAX_DIGITS}")
    if min_digits > max_digits:
        raise ValueError("min_digits must be <= max_digits")


def generate_place_value(
    seed: str,
    min_digits: int,
    max_digits: int,
) -> PlaceValueQuestion:
    """Generate one deterministic place-value question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        min_digits: Smallest allowed digit count, at least 2.
        max_digits: Largest allowed digit count, at most 4.
    """
    seed = _validate_seed(seed)
    _validate_bounds(min_digits, max_digits)

    digit_count = min_digits + (
        _sha256_int("digits", seed, min_digits, max_digits)
        % (max_digits - min_digits + 1)
    )

    lowest_number = 10 ** (digit_count - 1)
    number = lowest_number + (
        _sha256_int("number", seed, digit_count) % (9 * lowest_number)
    )

    place_index = _sha256_int("place", seed, number) % digit_count
    place = PLACE_NAMES[place_index]
    multiplier = PLACE_MULTIPLIERS[place_index]
    digit = (number // multiplier) % 10

    prompt = (
        f"In the number {number}, what value does the digit in the {place} place "
        "contribute? Give the exact value as a whole number."
    )
    return PlaceValueQuestion(
        number=number,
        place=place,
        digit=digit,
        answer_literal=str(digit * multiplier),
        prompt=prompt,
    )


def _scenario_seed(seed: str, stage: str) -> str:
    """Derive a bounded, stage-tagged generator seed from the caller's seed.

    The whole caller seed is hashed (never truncated) together with the mode
    tag, so transfer and confirmation draws are independent while callers
    keep the generator's 128-character seed contract.
    """
    payload = _FIELD_SEPARATOR.join([_SCENARIO_HASH_DOMAIN, stage, seed])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scenario_prompt(number: int, place: str, stage: str) -> str:
    """Original scenario wording for an already generated question."""
    if stage == "transfer":
        return (
            f"A robot parts inventory log totals {number} parts. "
            f"A technician needs the value contributed by the digit in the {place} place. "
            "What value does that digit contribute to the total? "
            "Give the exact value as a whole number."
        )
    return (
        f"A decimal counter display shows {number}. "
        f"A checker needs the value of the digit in the {place} position. "
        "What value does that digit contribute? "
        "Give the exact value as a whole number."
    )


def generate_place_value_scenario(
    seed: str,
    min_digits: int,
    max_digits: int,
    *,
    stage: Literal["transfer", "confirmation"],
) -> PlaceValueQuestion:
    """Generate one original scenario for the same place-value question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        min_digits: Smallest allowed digit count, at least 2.
        max_digits: Largest allowed digit count, at most 4.
        stage: ``"transfer"`` (robot-parts inventory log) or
            ``"confirmation"`` (decimal counter display).

    The caller's seed is domain-separated through a stage-tagged SHA-256
    digest before generation, so the two modes draw independently. The exact
    ``generate_place_value`` question is then returned with only ``prompt``
    replaced; every other field is untouched.
    """
    seed = _validate_seed(seed)
    if stage not in SCENARIO_STAGES:
        raise ValueError(
            f"stage must be 'transfer' or 'confirmation', not {stage!r}"
        )
    question = generate_place_value(
        _scenario_seed(seed, stage), min_digits, max_digits
    )
    return replace(
        question, prompt=_scenario_prompt(question.number, question.place, stage)
    )


__all__ = [
    "MAX_DIGITS",
    "MAX_SEED_CHARS",
    "MIN_DIGITS",
    "PLACE_NAMES",
    "PlaceValueQuestion",
    "SCENARIO_STAGES",
    "generate_place_value",
    "generate_place_value_scenario",
]
