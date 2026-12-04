"""Original deterministic scenarios for CBSE12-MAT-01F: matrix entry.

The scenario helper sits behind the inactive matrix-entry skill and reuses
the exact CBSE12-MAT-01A generator: ``transfer`` (a robot height-map grid of
signed height offsets relative to zero) and ``confirmation`` (an image
filter's grid of signed brightness adjustments) draws come from stage-specific
SHA-256 digests of the caller's seed — never truncated — while every other
field of the question is left untouched. The caller's 128-character UTF-8
seed contract is unchanged.

Both prompts print the full matrix with every row labelled and every exact
integer, state the one-based row-then-column convention, and ask for the
entry at the stated position. Neither prompt repeats or otherwise singles out
the requested value outside the printed matrix. Freshness beyond this helper —
prompt collisions, the later blocked-prompt loop — is left to that later loop;
this helper makes no collision-impossibility promise.

No ``random``, no float, no external data and no I/O. This module is
intentionally unwired: it is not wired into the graph, content, checkpoints,
registry or UI.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Literal

from mathmentor.matrix_entry import (
    MAX_SEED_CHARS,
    MatrixEntryQuestion,
    generate_matrix_entry,
)

_FIELD_SEPARATOR = "\x1f"
_SCENARIO_HASH_DOMAIN = "mathmentor.matrix_entry.scenario.v1"

SCENARIO_STAGES = ("transfer", "confirmation")


def _validate_seed(seed: object) -> str:
    # Same UTF-8 bounded nonempty policy as the matrix-entry generator,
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


def _scenario_prompt(
    entries: tuple[tuple[int, ...], ...], row: int, column: int, stage: str
) -> str:
    """Original scenario wording for an already generated question."""
    rows = len(entries)
    columns = len(entries[0])
    row_labels = " ".join(
        f"Row {index}: [{', '.join(str(value) for value in values)}]."
        for index, values in enumerate(entries, start=1)
    )
    if stage == "transfer":
        lead = (
            "A robot's height-map grid records signed height offsets "
            f"relative to zero. The grid has {rows} rows and {columns} columns. "
        )
        ask = f"What height offset is recorded in row {row}, column {column}? "
    else:
        lead = (
            "An image filter applies a grid of signed brightness adjustments "
            f"to a picture. The grid has {rows} rows and {columns} columns. "
        )
        ask = f"What adjustment is applied in row {row}, column {column}? "
    return (
        f"{lead}{row_labels} "
        "Rows are numbered from 1 starting at the top, and columns are "
        "numbered from 1 starting at the left. "
        f"{ask}Give the exact integer."
    )


def generate_matrix_entry_scenario(
    seed: str,
    *,
    stage: Literal["transfer", "confirmation"],
) -> MatrixEntryQuestion:
    """Generate one original scenario for the same matrix-entry question.

    Args:
        seed: Non-empty, valid UTF-8 string of at most 128 characters.
        stage: ``"transfer"`` (a robot height-map grid of signed height
            offsets relative to zero) or ``"confirmation"`` (an image
            filter's grid of signed brightness adjustments).

    The caller's seed is domain-separated through a stage-tagged SHA-256
    digest before generation, so the two modes draw independently. The exact
    ``generate_matrix_entry`` question is then returned with only ``prompt``
    replaced; every other field is untouched.
    """
    seed = _validate_seed(seed)
    if stage not in SCENARIO_STAGES:
        raise ValueError(
            f"stage must be 'transfer' or 'confirmation', not {stage!r}"
        )
    question = generate_matrix_entry(_scenario_seed(seed, stage))
    return replace(
        question,
        prompt=_scenario_prompt(question.entries, question.row, question.column, stage),
    )


__all__ = [
    "SCENARIO_STAGES",
    "generate_matrix_entry_scenario",
]
