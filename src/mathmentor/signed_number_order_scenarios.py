"""Original deterministic scenarios for FOUND-03D: signed-number order.

The scenario helper sits behind the inactive signed-number-order skill and
reuses the exact FOUND-03A generator: transfer (launch-site elevation readings)
and confirmation (counter changes relative to a starting value) draws come from
stage-specific SHA-256 digests of the caller's seed — never truncated — while
every other field of the question is left untouched. The caller's 128-character
UTF-8 seed contract is unchanged.

Both prompts print both signed values with an explicit label and ask for the
answer as a signed integer; neither states the relationship of the two values
or the answer. Freshness beyond this helper — prompt collisions, the later
blocked-prompt loop — is left to that later loop; this helper makes no
collision-impossibility promise.

No ``random``, no float, no external data and no I/O. This module is
intentionally unwired: it is not wired into the graph, content, checkpoints,
registry or UI.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Literal

from mathmentor.signed_number_order import (
    MAX_SEED_CHARS,
    SignedNumberOrderQuestion,
    generate_signed_number_order,
)

_FIELD_SEPARATOR = "\x1f"
_SCENARIO_HASH_DOMAIN = "mathmentor.signed_number_order.scenario.v1"

SCENARIO_STAGES = ("transfer", "confirmation")


def _validate_seed(seed: object) -> str:
    # Same UTF-8 bounded nonempty policy as the signed-number-order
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


def _scenario_prompt(left: int, right: int, stage: str) -> str:
    """Original scenario wording for an already generated question."""
    if stage == "transfer":
        return (
            "At a launch site, a sensor records two elevation readings relative to the launch level: "
            f"reading A is {left} and reading B is {right}. "
            "Which of the two readings is lower? "
            "Give the lower reading as a signed integer (including zero)."
        )
    return (
        "A counter tracks two changes relative to its starting value: "
        f"change A is {left} and change B is {right}. "
        "Which of the two changes is smaller? "
        "Give the smaller change as a signed integer (including zero)."
    )


def generate_signed_number_order_scenario(
    seed: str,
    *,
    stage: Literal["transfer", "confirmation"],
) -> SignedNumberOrderQuestion:
    """Generate one original scenario for the same signed-number order question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        stage: ``"transfer"`` (launch-site elevation readings relative to
            the launch level) or ``"confirmation"`` (counter changes relative
            to a starting value).

    The caller's seed is domain-separated through a stage-tagged SHA-256
    digest before generation, so the two modes draw independently. The exact
    ``generate_signed_number_order`` question is then returned with only
    ``prompt`` replaced; every other field is untouched.
    """
    seed = _validate_seed(seed)
    if stage not in SCENARIO_STAGES:
        raise ValueError(
            f"stage must be 'transfer' or 'confirmation', not {stage!r}"
        )
    question = generate_signed_number_order(_scenario_seed(seed, stage))
    return replace(
        question, prompt=_scenario_prompt(question.left, question.right, stage)
    )


__all__ = [
    "SCENARIO_STAGES",
    "generate_signed_number_order_scenario",
]
