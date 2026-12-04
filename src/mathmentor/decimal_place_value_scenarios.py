"""Original deterministic scenarios for FOUND-04D: decimal place value.

The scenario helper sits behind the inactive decimal-place-value skill and
reuses the exact FOUND-04A generator: ``transfer`` (a battery gauge reporting
a fraction of one full charge) and ``confirmation`` (a robot motion measured
as a fraction of one unit) draws come from stage-specific SHA-256 digests of
the caller's seed — never truncated — while every other field of the question
is left untouched. The caller's 128-character UTF-8 seed contract is unchanged.

Both prompts present the fraction ``n/d``, ask for the exact decimal amount
as a fraction of that one unit, and say an equivalent exact fraction is
accepted. Neither prompt states the decimal answer, converts it to a
percentage, or requests a unit symbol. Freshness beyond this helper — prompt
collisions, the later blocked-prompt loop — is left to that later loop; this
helper makes no collision-impossibility promise.

No ``random``, no float, no external data and no I/O. This module is
intentionally unwired: it is not wired into the graph, content, checkpoints,
registry or UI.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Literal

from mathmentor.decimal_place_value import (
    MAX_SEED_CHARS,
    DecimalPlaceValueQuestion,
    generate_decimal_place_value,
)

_FIELD_SEPARATOR = "\x1f"
_SCENARIO_HASH_DOMAIN = "mathmentor.decimal_place_value.scenario.v1"

SCENARIO_STAGES = ("transfer", "confirmation")


def _validate_seed(seed: object) -> str:
    # Same UTF-8 bounded nonempty policy as the decimal-place-value
    # generator, re-stated locally (no private import from that module).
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


def _scenario_seed(seed: str, stage: str) -> str:
    """Derive a bounded, stage-tagged generator seed from the caller's seed.

    The whole caller seed is hashed (never truncated) together with the
    stage tag, so transfer and confirmation draws are independent while
    callers keep the generator's 128-character seed contract.
    """
    payload = _FIELD_SEPARATOR.join([_SCENARIO_HASH_DOMAIN, stage, seed])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scenario_prompt(numerator: int, denominator: int, stage: str) -> str:
    """Original scenario wording for an already generated question."""
    if stage == "transfer":
        return (
            "A battery gauge reports "
            f"{numerator}/{denominator} of one full charge. "
            "What is that amount as a decimal fraction of the one full charge? "
            "Give the exact decimal. An equivalent exact fraction is also accepted, "
            "because the grader compares exact rational values."
        )
    return (
        "A robot motion is measured as "
        f"{numerator}/{denominator} of one unit. "
        "What is that measured motion as a decimal fraction of the one unit? "
        "Give the exact decimal. An equivalent exact fraction is also accepted, "
        "because the grader compares exact rational values."
    )


def generate_decimal_place_value_scenario(
    seed: str,
    *,
    stage: Literal["transfer", "confirmation"],
) -> DecimalPlaceValueQuestion:
    """Generate one original scenario for the same decimal place value question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        stage: ``"transfer"`` (a battery gauge reporting a fraction of one
            full charge) or ``"confirmation"`` (a robot motion measured as a
            fraction of one unit).

    The caller's seed is domain-separated through a stage-tagged SHA-256
    digest before generation, so the two modes draw independently. The exact
    ``generate_decimal_place_value`` question is then returned with only
    ``prompt`` replaced; every other field is untouched.
    """
    seed = _validate_seed(seed)
    if stage not in SCENARIO_STAGES:
        raise ValueError(
            f"stage must be 'transfer' or 'confirmation', not {stage!r}"
        )
    question = generate_decimal_place_value(_scenario_seed(seed, stage))
    return replace(
        question, prompt=_scenario_prompt(question.numerator, question.denominator, stage)
    )


__all__ = [
    "SCENARIO_STAGES",
    "generate_decimal_place_value_scenario",
]
