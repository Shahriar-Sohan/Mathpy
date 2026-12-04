"""Original deterministic scenarios for CBSE12-MAT-02F: transpose transfer.

The scenario helper sits behind the inactive matrix-transpose skill and reuses
the exact CBSE12-MAT-02B generator: ``transfer`` (a robot experiment table
whose rows are sensors and whose columns are time steps) and ``confirmation``
(a delivery route table whose rows are routes and whose columns are time
slots, reorganised to time-slot rows and route columns) draws come from
stage-specific SHA-256 digests of the caller's seed — never truncated — while
every other field of the question is left untouched. The caller's
128-character UTF-8 seed contract is unchanged.

Both prompts print the full table with every row labelled and every exact
integer, name the axes before and after the swap, and ask for the transpose
with a comma between columns, a semicolon between rows, and no brackets. The
expected transpose is computed by the canonical generator before the prompt
is built; neither prompt prints the transposed table or repeats the answer
separately. Freshness beyond this helper — prompt collisions, the later
blocked-prompt loop — is left to that later loop; this helper makes no
collision-impossibility promise.

This original exercise is pinned to one nearby slice of the official CBSE
Class XII Matrices chapter, page 7 (transpose of a matrix). It is not official
exam text and makes no equality, mastery or full-coverage claim.

No ``random``, no float, no external data and no I/O. This module is
intentionally unwired: it is not wired into the graph, content, checkpoints,
registry or UI.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Literal

from mathmentor.matrix_transpose import (
    MAX_SEED_CHARS,
    MatrixTransposeQuestion,
    generate_matrix_transpose,
)

_FIELD_SEPARATOR = "\x1f"
_SCENARIO_HASH_DOMAIN = "mathmentor.matrix_transpose.scenario.v1"

SCENARIO_STAGES = ("transfer", "confirmation")


def _validate_seed(seed: object) -> str:
    # Same UTF-8 bounded nonempty policy as the matrix-transpose generator,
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


def _scenario_seed(seed: str, stage: str) -> str:
    """Derive a bounded, stage-tagged generator seed from the caller's seed.

    The whole caller seed is hashed (never truncated) together with the
    stage tag, so transfer and confirmation draws are independent while
    callers keep the generator's 128-character seed contract.
    """
    payload = _FIELD_SEPARATOR.join([_SCENARIO_HASH_DOMAIN, stage, seed])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row_labels(entries: tuple[tuple[int, ...], ...]) -> str:
    """Render every displayed row with its one-based label, bracket-free."""
    return " ".join(
        f"Row {index}: {', '.join(str(value) for value in values)}."
        for index, values in enumerate(entries, start=1)
    )


def _scenario_prompt(
    entries: tuple[tuple[int, ...], ...], stage: str
) -> str:
    """Original scenario wording for an already generated question."""
    rows = len(entries)
    columns = len(entries[0])
    if stage == "transfer":
        lead = (
            "A robot experiment records signed sensor readings in a table. "
            "Each row is one sensor and each column is one time step. "
            f"The table has {rows} rows and {columns} columns. "
        )
        reorientation = (
            "The table is reorganised from one row per sensor and one column "
            "per time step to one row per time step and one column per sensor. "
        )
    else:
        lead = (
            "A delivery route table records signed time adjustments relative "
            "to the planned schedule. Each row is one route and each column "
            f"is one time slot. The table has {rows} rows and {columns} columns. "
        )
        reorientation = (
            "The table is reorganised from one row per route and one column "
            "per time slot to one row per time slot and one column per route. "
        )
    return (
        f"{lead}{_row_labels(entries)} {reorientation}"
        "What is the transposed table? "
        "Write the transpose with a comma between columns, a semicolon "
        "between rows, and no brackets."
    )


def generate_matrix_transpose_scenario(
    seed: str,
    *,
    stage: Literal["transfer", "confirmation"],
) -> MatrixTransposeQuestion:
    """Generate one original scenario for the same matrix-transpose question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        stage: ``"transfer"`` (a robot experiment table switching its
            sensor and time axes) or ``"confirmation"`` (a delivery route
            table reorganised from route/time to time/route axes).

    The caller's seed is domain-separated through a stage-tagged SHA-256
    digest before generation, so the two modes draw independently. The exact
    ``generate_matrix_transpose`` question is then returned with only
    ``prompt`` replaced; every other field is untouched.
    """
    seed = _validate_seed(seed)
    if stage not in SCENARIO_STAGES:
        raise ValueError(
            f"stage must be 'transfer' or 'confirmation', not {stage!r}"
        )
    question = generate_matrix_transpose(_scenario_seed(seed, stage))
    return replace(
        question,
        prompt=_scenario_prompt(question.entries, stage),
    )


__all__ = [
    "SCENARIO_STAGES",
    "generate_matrix_transpose_scenario",
]
