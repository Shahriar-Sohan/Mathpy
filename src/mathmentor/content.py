"""Deterministic seeded question variant generation for beginner skills.

The beginner journey is *original* content: prompts are written from the
spec (never copied from the syllabus or any source). Generation is fully
deterministic — the same (spec, seed) always produces the same question —
via SHA-256 rather than ``random``.

The following families are supported:

* ``count_items`` — learner is shown a drawn set of items and counts them.
* ``equal_groups`` — learner distributes N = groups x per_group items into
  equal groups and reports the per-group count.
* ``symbolic_equivalence`` — learner is shown a factored one-variable
  polynomial (a bounded product of ``(x + p)`` factors with a small positive
  lead coefficient) and is asked to expand it. Generation is bounded: degree
  from the spec's min/max bounds (2..3 for the beginner graph), constants in
  [1, 9], lead coefficient in {1, 2}. The expected answer is the fully expanded
  canonical literal, and the prompt authorises an expanded-form intent: the
  answer must be fully expanded (equivalent expanded sums in any order, benign
  parentheses and rational/decimal coefficients pass; copied prompt forms,
  unexpanded products, powers of variable-bearing sums and partial expansions
  are rejected). Grading enforces that intent through the exact bounded
  symbolic engine.
* ``determinant_2x2`` — learner is shown a 2x2 matrix with varied whole-number
  entries (bounded by the spec's min/max bounds, 1..9 for the Grade XII beginner
  graph) and computes its determinant ``a*d - b*c``. Generation is bounded:
  entries are plain integers in [1, 9], so the determinant stays within
  [-80, 80]. The expected answer is the exact integer literal; grading goes
  through the shared strict numeric grader.
* ``fraction_parts`` — learner is shown one whole strip split into
  ``denominator`` equal sections with ``numerator`` of them shaded (both
  bounded by the spec's min/max denominator bounds, 2..12) and reports the
  shaded fraction. Generation delegates to the verified
  ``fraction_parts.generate_fraction_parts`` generator; the exact unreduced
  ``numerator/denominator`` literal is graded by the shared exact numeric
  grader, so any equivalent fraction is accepted.
* ``place_value`` — learner is shown a whole number with between 2 and 4
  digits (bounded by the spec's min/max digit-count bounds) and reports the
  value contributed by the digit in a selected one of the places that number
  actually has. Generation delegates to the verified
  ``place_value.generate_place_value`` generator; the exact integer
  contribution literal is graded by the shared exact numeric grader.
* ``signed_number_order`` — learner is shown two distinct readings in
  [-20, 20] and reports which of the two readings is smaller; the answer is
  the numeric minimum as a canonical signed integer literal. Generation
  delegates to the verified ``signed_number_order.generate_signed_number_order``
  generator; the exact integer literal is graded by the shared exact numeric
  grader. The spec's min_value/max_value describe the fixed magnitude envelope
  (exactly 1..20), not signed endpoints.
* ``decimal_place_value`` — learner is shown a proper fraction ``n/d`` with
  ``d`` in {10, 100} (bounded by the spec's min/max denominator bounds,
  exactly 10..100) and reports the exact decimal: a one-place tenths rendering
  or a two-place hundredths rendering built with integer and string formatting
  only. Generation delegates to the verified
  ``decimal_place_value.generate_decimal_place_value`` generator; the exact
  decimal ``answer_literal`` is graded by the shared exact rational grader, so
  an equivalent exact fraction (including its reduced form) is accepted. The
  spec's min_value/max_value describe the fixed denominator envelope (exactly
  10..100), not realistic ranges.
* ``matrix_entry`` — learner is shown a 2-3 by 2-3 matrix with explicitly
  labelled rows and asked for the entry at a stated one-based row and column
  (bounded by the spec's min/max dimension bounds, exactly 2..3). Generation
  delegates to the verified ``matrix_entry.generate_matrix_entry`` generator;
  the exact integer ``answer_literal`` is graded by the shared exact numeric
  grader. The spec's min_value/max_value describe the fixed dimension envelope
  (exactly 2..3), not entry bounds.
* ``matrix_transpose`` — learner is shown a 2-3 by 2-3 matrix with explicitly
  labelled rows and asked for its transpose, written with commas between
  columns and semicolons between rows (bounded by the spec's min/max dimension
  bounds, exactly 2..3). Generation delegates to the verified
  ``matrix_transpose.generate_matrix_transpose`` generator; the exact
  ``answer_literal`` is graded by the shared exact matrix grader. The spec's
  min_value/max_value describe the fixed dimension envelope (exactly 2..3),
  not entry bounds.

The module rejects an unknown family or malformed bounds with
``GraphValidationError`` instead of degrading.
"""
from __future__ import annotations

import hashlib
import re

from .contracts import EXPANDED_INTENT, AnswerSpec, ExerciseSpec, Question
from .errors import GraphValidationError
from .fraction_parts import MAX_DENOMINATOR, MIN_DENOMINATOR, generate_fraction_parts
from .place_value import MAX_DIGITS, MIN_DIGITS, generate_place_value
from .decimal_place_value import generate_decimal_place_value
from .matrix_entry import MAX_DIMENSION, MIN_DIMENSION, generate_matrix_entry
from .matrix_transpose import (
    MAX_DIMENSION as MATRIX_TRANSPOSE_MAX_DIMENSION,
    MIN_DIMENSION as MATRIX_TRANSPOSE_MIN_DIMENSION,
    generate_matrix_transpose,
)
from .signed_number_order import generate_signed_number_order

SUPPORTED_FAMILIES = (
    "count_items",
    "equal_groups",
    "symbolic_equivalence",
    "determinant_2x2",
    "fraction_parts",
    "place_value",
    "signed_number_order",
    "decimal_place_value",
    "matrix_entry",
    "matrix_transpose",
)
_MAX_ITEMS = 999_999

# Symbolic family bounds (keep the beginner graphs well under the symbolic
# engine's own caps and well inside MAX_POLY_DEGREE = 30).
SYMBOLIC_MIN_DEGREE = 2
SYMBOLIC_MAX_DEGREE = 3
SYMBOLIC_MIN_CONSTANT = 1
SYMBOLIC_MAX_CONSTANT = 9
SYMBOLIC_LEAD_COEFFICIENTS = (1, 2)

# Determinant family bounds (beginner-bounded whole-number entries).
DETERMINANT_MIN_ENTRY = 1
DETERMINANT_MAX_ENTRY = 9


def _hash_int(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _validate_spec(spec: ExerciseSpec) -> None:
    if spec.family not in SUPPORTED_FAMILIES:
        raise GraphValidationError(
            f"unknown exercise family {spec.family!r}; expected one of {SUPPORTED_FAMILIES}"
        )
    if not spec.context or not isinstance(spec.context, str):
        raise GraphValidationError("exercise spec context must be a non-empty string")
    if not isinstance(spec.min_value, int) or not isinstance(spec.max_value, int):
        raise GraphValidationError("exercise spec min_value/max_value must be integers")
    if spec.min_value < 1:
        raise GraphValidationError("exercise spec min_value must be >= 1")
    if spec.max_value < spec.min_value:
        raise GraphValidationError(
            f"exercise spec max_value ({spec.max_value}) must be >= min_value ({spec.min_value})"
        )
    if spec.family == "equal_groups":
        if not isinstance(spec.min_groups, int) or not isinstance(spec.max_groups, int):
            raise GraphValidationError(
                "equal_groups spec requires integer min_groups and max_groups"
            )
        if spec.min_groups < 2:
            raise GraphValidationError("equal_groups min_groups must be >= 2")
        if spec.max_groups < spec.min_groups:
            raise GraphValidationError(
                "equal_groups max_groups must be >= min_groups"
            )
        if spec.min_value * spec.min_groups > _MAX_ITEMS:
            raise GraphValidationError("equal_groups total items exceed limits")
        if spec.max_value * spec.max_groups > _MAX_ITEMS:
            raise GraphValidationError("equal_groups total items exceed limits")
    elif spec.family == "symbolic_equivalence":
        if spec.min_value < SYMBOLIC_MIN_DEGREE:
            raise GraphValidationError(
                f"symbolic_equivalence min_value (degree) must be >= {SYMBOLIC_MIN_DEGREE}"
            )
        if spec.max_value > SYMBOLIC_MAX_DEGREE:
            raise GraphValidationError(
                f"symbolic_equivalence max_value (degree) must be <= {SYMBOLIC_MAX_DEGREE}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "symbolic_equivalence spec must not carry min_groups/max_groups"
            )
    elif spec.family == "determinant_2x2":
        if spec.min_value < DETERMINANT_MIN_ENTRY:
            raise GraphValidationError(
                f"determinant_2x2 min_value (entry) must be >= {DETERMINANT_MIN_ENTRY}"
            )
        if spec.max_value > DETERMINANT_MAX_ENTRY:
            raise GraphValidationError(
                f"determinant_2x2 max_value (entry) must be <= {DETERMINANT_MAX_ENTRY}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "determinant_2x2 spec must not carry min_groups/max_groups"
            )
    elif spec.family == "fraction_parts":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as denominator bounds 1/0.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "fraction_parts min_value/max_value must be integers, not booleans"
            )
        if spec.min_value < MIN_DENOMINATOR:
            raise GraphValidationError(
                f"fraction_parts min_value (denominator) must be >= {MIN_DENOMINATOR}"
            )
        if spec.max_value > MAX_DENOMINATOR:
            raise GraphValidationError(
                f"fraction_parts max_value (denominator) must be <= {MAX_DENOMINATOR}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "fraction_parts spec must not carry min_groups/max_groups"
            )
    elif spec.family == "place_value":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as digit-count bounds 1/0.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "place_value min_value/max_value must be integers, not booleans"
            )
        if spec.min_value < MIN_DIGITS:
            raise GraphValidationError(
                f"place_value min_value (digit) must be >= {MIN_DIGITS}"
            )
        if spec.max_value > MAX_DIGITS:
            raise GraphValidationError(
                f"place_value max_value (digit) must be <= {MAX_DIGITS}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "place_value spec must not carry min_groups/max_groups"
            )
    elif spec.family == "signed_number_order":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as magnitude bounds 1/0.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "signed_number_order min_value/max_value must be integers, not booleans"
            )
        # The declared magnitude envelope is fixed: exactly 1..20.
        if spec.min_value != 1:
            raise GraphValidationError(
                "signed_number_order min_value (magnitude) must be 1"
            )
        if spec.max_value != 20:
            raise GraphValidationError(
                "signed_number_order max_value (magnitude) must be 20"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "signed_number_order spec must not carry min_groups/max_groups"
            )
    elif spec.family == "decimal_place_value":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as denominator bounds.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "decimal_place_value min_value/max_value must be integers, not booleans"
            )
        # The fixed denominator envelope is exactly 10..100: the generator
        # draws only 10 or 100, so no other choice is allowed.
        if spec.min_value != 10:
            raise GraphValidationError(
                "decimal_place_value min_value (denominator) must be 10"
            )
        if spec.max_value != 100:
            raise GraphValidationError(
                "decimal_place_value max_value (denominator) must be 100"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "decimal_place_value spec must not carry min_groups/max_groups"
            )
    elif spec.family == "matrix_entry":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as dimension bounds.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "matrix_entry min_value/max_value must be integers, not booleans"
            )
        # The fixed dimension envelope is exactly 2..3: the generator draws
        # only 2- or 3-row/column matrices, so no other choice is allowed.
        if spec.min_value != MIN_DIMENSION:
            raise GraphValidationError(
                f"matrix_entry min_value (dimension) must be {MIN_DIMENSION}"
            )
        if spec.max_value != MAX_DIMENSION:
            raise GraphValidationError(
                f"matrix_entry max_value (dimension) must be {MAX_DIMENSION}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "matrix_entry spec must not carry min_groups/max_groups"
            )
    elif spec.family == "matrix_transpose":
        # bool is an int subclass; reject it explicitly rather than treating
        # True/False as dimension bounds.
        if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
            raise GraphValidationError(
                "matrix_transpose min_value/max_value must be integers, not booleans"
            )
        # The fixed dimension envelope is exactly 2..3: the generator draws
        # only 2- or 3-row/column matrices, so no other choice is allowed.
        if spec.min_value != MATRIX_TRANSPOSE_MIN_DIMENSION:
            raise GraphValidationError(
                "matrix_transpose min_value (dimension) must be "
                f"{MATRIX_TRANSPOSE_MIN_DIMENSION}"
            )
        if spec.max_value != MATRIX_TRANSPOSE_MAX_DIMENSION:
            raise GraphValidationError(
                "matrix_transpose max_value (dimension) must be "
                f"{MATRIX_TRANSPOSE_MAX_DIMENSION}"
            )
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "matrix_transpose spec must not carry min_groups/max_groups"
            )
    else:
        if spec.min_groups is not None or spec.max_groups is not None:
            raise GraphValidationError(
                "count_items spec must not carry min_groups/max_groups"
            )


def build_prompt(spec: ExerciseSpec, value, groups: int | None = None) -> str:
    """Build a deterministic learner-facing prompt for a spec.

    ``value`` is the generated parameter for the spec: item count
    (count_items), per-group count (equal_groups), or the factored target
    expression string (symbolic_equivalence).
    """
    if spec.family == "count_items":
        items = " ".join("●" for _ in range(value))
        return f"Count the {spec.context}: {items}"
    if spec.family == "equal_groups":
        if groups is None:
            raise GraphValidationError("equal_groups prompt needs a group count")
        total = value * groups
        return (
            f"You have {total} {spec.context}. Divide them into {groups} equal groups. "
            "How many of them are in each group?"
        )
    if spec.family == "symbolic_equivalence":
        if not isinstance(value, str):
            raise GraphValidationError(
                "symbolic_equivalence prompt needs the factored expression string"
            )
        return f"Expand the following {spec.context}: {value}"
    if spec.family == "determinant_2x2":
        if not (isinstance(value, (list, tuple)) and len(value) == 4):
            raise GraphValidationError(
                "determinant_2x2 prompt needs a 4-entry (a, b, c, d) tuple"
            )
        a, b, c, d = value
        return (
            "Compute the determinant of the following 2x2 matrix: "
            f"[[{a}, {b}], [{c}, {d}]]"
        )
    raise GraphValidationError(f"unknown exercise family {spec.family!r}")


def _factored_literal(lead: int, constants: list[int]) -> str:
    factors = "*".join(f"(x + {p})" for p in constants)
    if lead == 1:
        return factors
    return f"{lead}*{factors}"


def _canonical_literal(terms: dict[int, int]) -> str:
    """Fully expanded canonical literal, all-positive coefficients."""
    pieces: list[str] = []
    for d in sorted(terms, reverse=True):
        c = terms[d]
        if c == 0:
            continue
        if d == 0:
            pieces.append(str(c))
        elif c == 1:
            pieces.append("x" if d == 1 else f"x^{d}")
        elif d == 1:
            pieces.append(f"{c}*x")
        else:
            pieces.append(f"{c}*x^{d}")
    return " + ".join(pieces)


def _symbolic_question_dict(
    spec: ExerciseSpec,
    seed: int,
    *,
    prompt_template: str = "standard",
    context: str | None = None,
) -> dict:
    """Deterministic symbolic question payload for one seed.

    ``prompt_template`` is "standard" (regular), "transfer", or
    "confirmation"; ``context`` is the alternate context used only for
    confirmations.
    """
    h = _hash_int(f"symbolic_equivalence:{prompt_template}:{seed}")
    degree = spec.min_value + h % (spec.max_value - spec.min_value + 1)
    lead = SYMBOLIC_LEAD_COEFFICIENTS[(h >> 8) % len(SYMBOLIC_LEAD_COEFFICIENTS)]
    constants = []
    for i in range(degree):
        constants.append(
            SYMBOLIC_MIN_CONSTANT
            + ((h >> (16 + 9 * i)) & 0xFF) % (SYMBOLIC_MAX_CONSTANT - SYMBOLIC_MIN_CONSTANT + 1)
        )
    terms: dict[int, int] = {0: lead}
    for p in constants:
        new: dict[int, int] = {}
        for d, c in terms.items():
            new[d] = new.get(d, 0) + c * p
            new[d + 1] = new.get(d + 1, 0) + c
        terms = new
    factored = _factored_literal(lead, constants)
    canonical = _canonical_literal(terms)
    if prompt_template == "transfer":
        prompt = (
            f"A robotics workshop models a part fit as {factored}. "
            "Rewrite the fit model in expanded form."
        )
    elif prompt_template == "confirmation":
        if context is None:
            raise GraphValidationError("confirmation requires an alternate context")
        prompt = f"An algebra {context} asks you to expand: {factored}"
    else:
        prompt = f"Expand the following {spec.context}: {factored}"
    return {
        "kind": "symbolic_equivalence",
        "prompt": prompt,
        "answer_value": canonical,
        "answer_intent": EXPANDED_INTENT,
        "seed": seed,
    }


def _determinant_prompt(a, b, c, d, spec, variant="standard", context=None) -> str:
    matrix = f"[[{a}, {b}], [{c}, {d}]]"
    if variant == "transfer":
        return (
            "A robot parts workshop tracks two product lines across two stages "
            f"with this 2x2 matrix: {matrix}. Find the determinant of the matrix."
        )
    if variant == "confirmation":
        if context is None:
            raise GraphValidationError("confirmation requires an alternate context")
        return (
            f"An {context} has the following 2x2 matrix: {matrix}. "
            "Find its determinant."
        )
    return f"Compute the determinant of the following 2x2 matrix: {matrix}"


def _determinant_question_dict(
    spec: ExerciseSpec,
    seed: int,
    *,
    variant: str = "standard",
    context: str | None = None,
) -> dict:
    """Deterministic determinant question payload for one seed.

    ``variant`` is "standard" (regular), "transfer" (the application item),
    or "confirmation" (regular confirmation question with an alternate context).
    Every entry is a plain integer in [min_value, max_value]; the answer is the
    exact integer determinant ``a*d - b*c``.
    """
    h = _hash_int(f"determinant_2x2:{variant}:{seed}")
    span = spec.max_value - spec.min_value + 1
    a = spec.min_value + (h & 0xFF) % span
    b = spec.min_value + ((h >> 8) & 0xFF) % span
    c = spec.min_value + ((h >> 16) & 0xFF) % span
    d = spec.min_value + ((h >> 24) & 0xFF) % span
    return {
        "kind": "determinant_2x2",
        "prompt": _determinant_prompt(a, b, c, d, spec, variant, context),
        "answer_value": str(a * d - b * c),
        "seed": seed,
        "entries": (a, b, c, d),
        "application": variant == "transfer",
    }


def generate_question(spec: ExerciseSpec, seed: int) -> Question:
    """Generate a single deterministic question for ``spec`` and ``seed``."""
    _validate_spec(spec)
    if not isinstance(seed, int):
        raise GraphValidationError("seed must be an integer")

    if spec.family == "fraction_parts":
        # FOUND-01A's generator owns the deterministic choices and the exact
        # authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their decimal
        # form is a stable, short generator seed.
        parts = generate_fraction_parts(str(seed), spec.min_value, spec.max_value)
        return Question(
            id=f"q.fraction_parts.{seed}",
            skill_id="",
            kind="fraction_parts",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="fraction", value=parts.answer_literal),
            seed=seed,
        )

    if spec.family == "place_value":
        # FOUND-02A's generator owns the deterministic choices and the exact
        # authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their
        # decimal form is a stable, short generator seed.
        parts = generate_place_value(str(seed), spec.min_value, spec.max_value)
        return Question(
            id=f"q.place_value.{seed}",
            skill_id="",
            kind="place_value",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="integer", value=parts.answer_literal),
            seed=seed,
        )

    if spec.family == "signed_number_order":
        # FOUND-03A's generator owns the deterministic choices and the exact
        # authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their decimal
        # form is a stable, short generator seed.
        parts = generate_signed_number_order(str(seed))
        return Question(
            id=f"q.signed_number_order.{seed}",
            skill_id="",
            kind="signed_number_order",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="integer", value=parts.smaller_literal),
            seed=seed,
        )

    if spec.family == "decimal_place_value":
        # FOUND-04A's generator owns the deterministic choices and the exact
        # authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their decimal
        # form is a stable, short generator seed.
        parts = generate_decimal_place_value(str(seed))
        return Question(
            id=f"q.decimal_place_value.{seed}",
            skill_id="",
            kind="decimal_place_value",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="fraction", value=parts.answer_literal),
            seed=seed,
        )

    if spec.family == "matrix_entry":
        # CBSE12-MAT-01A's generator owns the deterministic choices and the
        # exact authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their decimal
        # form is a stable, short generator seed.
        parts = generate_matrix_entry(str(seed))
        return Question(
            id=f"q.matrix_entry.{seed}",
            skill_id="",
            kind="matrix_entry",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="integer", value=parts.answer_literal),
            seed=seed,
        )

    if spec.family == "matrix_transpose":
        # CBSE12-MAT-02B's generator owns the deterministic choices and the
        # exact authored prompt; this module only maps them onto the Question
        # contract. Seeds are normal bounded ints internally, so their decimal
        # form is a stable, short generator seed.
        parts = generate_matrix_transpose(str(seed))
        return Question(
            id=f"q.matrix_transpose.{seed}",
            skill_id="",
            kind="matrix_transpose",
            prompt=parts.prompt,
            answer=AnswerSpec(kind="matrix", value=parts.answer_literal),
            seed=seed,
        )

    h = _hash_int(f"{spec.family}:{seed}")

    if spec.family == "count_items":
        value = spec.min_value + h % (spec.max_value - spec.min_value + 1)
        prompt = build_prompt(spec, value)
        answer_kind = "integer"
        return Question(
            id=f"q.count_items.{seed}",
            skill_id="",  # caller sets skill_id when attaching to a skill
            kind="count_items",
            prompt=prompt,
            answer=AnswerSpec(kind=answer_kind, value=str(value)),
            seed=seed,
        )

    if spec.family == "equal_groups":
        if spec.min_groups is None or spec.max_groups is None:
            raise GraphValidationError("equal_groups spec requires min_groups and max_groups")
        per_group = spec.min_value + h % (spec.max_value - spec.min_value + 1)
        groups = spec.min_groups + (h >> 8) % (spec.max_groups - spec.min_groups + 1)
        prompt = build_prompt(spec, per_group, groups)
        return Question(
            id=f"q.equal_groups.{seed}",
            skill_id="",
            kind="equal_groups",
            prompt=prompt,
            answer=AnswerSpec(kind="integer", value=str(per_group)),
            seed=seed,
        )

    if spec.family == "symbolic_equivalence":
        payload = _symbolic_question_dict(spec, seed, prompt_template="standard")
        return Question(
            id=f"q.symbolic_equivalence.{seed}",
            skill_id="",
            kind="symbolic_equivalence",
            prompt=payload["prompt"],
            answer=AnswerSpec(kind="expression", value=payload["answer_value"], intent=payload["answer_intent"]),
            seed=seed,
        )

    if spec.family == "determinant_2x2":
        payload = _determinant_question_dict(spec, seed, variant="standard")
        return Question(
            id=f"q.determinant_2x2.{seed}",
            skill_id="",
            kind="determinant_2x2",
            prompt=payload["prompt"],
            answer=AnswerSpec(kind="integer", value=payload["answer_value"]),
            seed=seed,
        )

    raise GraphValidationError(f"unknown exercise family {spec.family!r}")


def generate_variants(spec: ExerciseSpec, seeds) -> list:
    """Generate a fresh, deterministically distinct question per seed."""
    if not isinstance(seeds, (list, tuple)):
        raise GraphValidationError("seeds must be a list or tuple of integers")
    return [generate_question(spec, seed) for seed in seeds]


# Public variant: attach a skill_id when persisting generated questions.
def attach_skill(question: Question, skill_id: str) -> Question:
    return Question(
        id=question.id,
        skill_id=skill_id,
        kind=question.kind,
        prompt=question.prompt,
        answer=question.answer,
        seed=question.seed,
    )


# Answer-kind mapping shared by the graph validators, checkpoint evaluation
# and the store, so a generated question always grades against the exact
# answer kind its family produces.
ANSWER_KIND_FOR_FAMILY = {
    "count_items": "integer",
    "equal_groups": "integer",
    "symbolic_equivalence": "expression",
    "determinant_2x2": "integer",
    "fraction_parts": "fraction",
    "place_value": "integer",
    "signed_number_order": "integer",
    "decimal_place_value": "fraction",
    "matrix_entry": "integer",
    "matrix_transpose": "matrix",
}

# Explicit, prompt-scoped answer-form intents authored per family. A family
# that does not appear here grades under the generic equivalence rule.
ANSWER_INTENT_FOR_FAMILY = {
    "symbolic_equivalence": EXPANDED_INTENT,
}
