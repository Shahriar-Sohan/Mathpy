"""Independent beginner checkpoint evidence (F2b).

A checkpoint is a *persistent* set of ten distinct, server-generated question
prompts derived from the skill graph's exercise spec. The private keys
(answer literals) are stored server-side and never disclosed before scoring.
The first submission is atomic and one-shot. Checkpoints have no hint
mechanism. Passing requires 8/10 correct INCLUDING the application item.
A single pass never grants mastery: mastery is granted only after a fresh
confirmation checkpoint (a separate checkpoint identity) passes on a later
UTC date.

Layout of the ten questions:
* Position 0 is the application item — a genuine contextual transfer
  question for the skill (e.g. counting robot inventory and comparing
  capacity, equal groups in packed robot parts, or a robot sensor panel with
  equal sensing zones) with an independently generated answer.
* Positions 1..9 are standard generated questions.
* For a *confirmation*, positions 1..9 use alternate contexts/templates (not
  the spec's nominal context) and every prompt — including the application
  item — must differ from the passing checkpoint's prompts. For the
  ``fraction_parts`` family the application item is a robot sensor panel and
  confirmation questions use an original whole-board grid-row wording. For the
  ``place_value`` family the application item is a robot-parts inventory log and
  confirmation questions use an original decimal counter display wording. For the
  ``signed_number_order`` family the application item is a launch-site elevation
  readings transfer and confirmation questions use an original counter changes
  wording. For the ``decimal_place_value`` family the application item is a
  battery gauge transfer and confirmation questions use an original robot motion
  wording. For the ``matrix_entry`` family the application item is a robot
  height-map grid transfer and confirmation questions use an original image
  filter grid wording. For the ``matrix_transpose`` family the application
  item is a robot experiment sensor-by-time table transfer and confirmation
  questions use an original delivery route table wording.

This module is pure logic and never touches the database; the Store layer
is responsible for persistence. Tests drive the clock via injection.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Any, Callable, Literal, Optional, Sequence

from .content import (
    ANSWER_INTENT_FOR_FAMILY,
    ANSWER_KIND_FOR_FAMILY,
    generate_question,
    _determinant_question_dict,
    _symbolic_question_dict,
)
from .contracts import AnswerSpec, ExerciseSpec
from .errors import GraphValidationError
from .fraction_parts import FractionParts, MAX_SEED_CHARS, generate_fraction_parts
from .grading import grade_answer_spec
from .place_value import PlaceValueQuestion, generate_place_value_scenario
from .signed_number_order_scenarios import generate_signed_number_order_scenario
from .decimal_place_value_scenarios import generate_decimal_place_value_scenario
from .matrix_entry_scenarios import generate_matrix_entry_scenario
from .matrix_transpose_scenarios import generate_matrix_transpose_scenario

MAX_SEED = 1_000_000
QUESTIONS_PER_CHECKPOINT = 10
APPLICATION_POSITION = 0  # the application item is always position 0
MIN_CORRECT = 8  # 8/10, including the application item
MAX_GENERATION_ATTEMPTS = 200

CHECKPOINT_KINDS = ("checkpoint", "confirmation")

# Transfer application context (vs the spec's nominal context, e.g. counters).
TRANSFER_CONTEXT = "robot parts"

# Alternate contexts for confirmation regular questions (distinct from the
# spec's nominal context and from the transfer context). Deliberately small:
# the distinct-prompt guarantee must hold even when this pool is tiny.
CONFIRMATION_CONTEXTS = (
    "robot wheels",
    "spare battery cells",
    "robot sensors",
    "spare robot arms",
)

# Alternate contexts for the symbolic_equivalence family's confirmation
# questions (distinct from its nominal "algebraic expression" context).
SYMBOLIC_CONFIRMATION_CONTEXTS = (
    "lab notebook",
    "theory draft",
    "workshop reference",
    "desk worksheet",
)

# Alternate contexts for the determinant_2x2 family's confirmation
# questions (distinct from its nominal "2x2 matrix" context).
DETERMINANT_CONFIRMATION_CONTEXTS = (
    "inventory ledger",
    "workshop reference",
    "assembly manifest",
    "spare-parts registry",
)


def _confirmation_context_pool(family: str):
    if family == "symbolic_equivalence":
        return SYMBOLIC_CONFIRMATION_CONTEXTS
    if family == "determinant_2x2":
        return DETERMINANT_CONFIRMATION_CONTEXTS
    return CONFIRMATION_CONTEXTS


# Stage-separated seed strings for the fraction_parts generator. That
# generator takes a short string seed (at most MAX_SEED_CHARS characters), so
# each checkpoint stage derives a bounded string from the server integer seed
# instead of passing the integer itself. Separation keeps the application
# transfer and the later confirmation draws independent while the server seed
# remains the only entropy source.
_FRACTION_SEED_PREFIX = "mathmentor.checkpoint.fraction_parts.v1"
_FRACTION_CONFIRMATION_STAGE = "confirmation"

_TRANSFER_SPARE_SLOTS = 10  # spare shelf slots generated in 1..10


class CheckpointGenerationError(Exception):
    """Raised when a checkpoint cannot be generated (distinct prompts)."""


def _server_seed() -> int:
    return secrets.randbelow(MAX_SEED)


def _hash_int(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def _validate_generation_spec(spec: ExerciseSpec) -> None:
    if spec.family not in (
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
    ):
        raise GraphValidationError(
            f"unknown exercise family {spec.family!r}; "
            "expected one of ('count_items', 'equal_groups', "
            "'symbolic_equivalence', 'determinant_2x2', 'fraction_parts', "
            "'place_value', 'signed_number_order', 'decimal_place_value', "
            "'matrix_entry', 'matrix_transpose')"
        )


def _fraction_seed(stage: str, seed: int) -> str:
    """Bounded, stage-separated generator seed string for a fraction stage.

    ``stage`` names the checkpoint stage (e.g. ``"transfer:standard"`` or
    ``"confirmation"``); the server-provided integer seed stays the only
    entropy source. The result must fit the generator's string-seed bound.
    """
    seed_text = f"{_FRACTION_SEED_PREFIX}:{stage}:{seed}"
    if len(seed_text) > MAX_SEED_CHARS:
        raise GraphValidationError(
            f"fraction_parts checkpoint seed exceeds {MAX_SEED_CHARS} characters"
        )
    return seed_text


def _generate_fraction_question(
    spec: ExerciseSpec, seed: int, *, stage: str
) -> FractionParts:
    """Generate a fraction question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the spec's
    denominator bounds are validated here explicitly (the generator rejects
    malformed bounds with ``ValueError``; checkpoint callers consistently see
    ``GraphValidationError``). ``min_groups``/``max_groups`` are never valid
    for this family.
    """
    if spec.min_groups is not None or spec.max_groups is not None:
        raise GraphValidationError(
            "fraction_parts spec must not carry min_groups/max_groups"
        )
    try:
        return generate_fraction_parts(
            _fraction_seed(stage, seed), spec.min_value, spec.max_value
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _place_value_seed(seed: int, *, variant: str = "standard") -> str:
    """Bounded generator seed string for one place_value transfer stage.

    The ordinary transfer keeps the plain server seed (the same string the
    standard generator sees). The confirmation transfer is domain-separated
    from the ordinary transfer through the existing hash bounded by
    ``MAX_SEED``, so a fresh confirmation cannot reuse the ordinary transfer's
    draw even though both stages use the same ``"transfer"`` scenario wording.
    """
    if variant == "confirmation":
        return str(_hash_int(f"transfer:confirmation:place_value:{seed}") % MAX_SEED)
    return str(seed)


def _generate_place_value_question(
    spec: ExerciseSpec,
    seed: int,
    *,
    stage: str,
    variant: str = "standard",
) -> PlaceValueQuestion:
    """Generate one place_value question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the spec's
    digit-count bounds are validated here explicitly (the generator rejects
    malformed bounds with ``ValueError``; checkpoint callers consistently see
    ``GraphValidationError``). ``min_groups``/``max_groups`` are never valid
    for this family.
    """
    if spec.min_groups is not None or spec.max_groups is not None:
        raise GraphValidationError(
            "place_value spec must not carry min_groups/max_groups"
        )
    try:
        return generate_place_value_scenario(
            _place_value_seed(seed, variant=variant),
            spec.min_value,
            spec.max_value,
            stage=stage,
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _signed_number_order_seed(seed: int, *, variant: str = "standard") -> str:
    """Bounded generator seed string for one signed_number_order transfer stage.

    The ordinary transfer keeps the plain server seed (the same string the
    standard generator sees). The confirmation transfer is domain-separated
    from the ordinary transfer through the existing hash bounded by
    ``MAX_SEED``, so a fresh confirmation cannot reuse the ordinary transfer's
    draw even though both stages use the same ``"transfer"`` scenario wording.
    """
    if variant == "confirmation":
        return str(_hash_int(f"transfer:confirmation:signed_number_order:{seed}") % MAX_SEED)
    return str(seed)


def _generate_signed_number_order_question(
    spec: ExerciseSpec,
    seed: int,
    *,
    stage: str,
    variant: str = "standard",
):
    """Generate one signed_number_order question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the fixed
    magnitude envelope (exactly 1..20) and the absence of group bounds are
    validated here explicitly — the scenario helper only owns the bounded seed
    and the deterministic question. The context is fixed to the standard
    wording by stage; no alternate context is drawn for this family.
    """
    if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
        raise GraphValidationError(
            "signed_number_order min_value/max_value must be integers, not booleans"
        )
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
    try:
        return generate_signed_number_order_scenario(
            _signed_number_order_seed(seed, variant=variant),
            stage=stage,
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _decimal_place_value_seed(seed: int, *, variant: str = "standard") -> str:
    """Bounded generator seed string for one decimal_place_value transfer stage.

    The ordinary transfer keeps the plain server seed (the same string the
    standard generator sees). The confirmation transfer is domain-separated
    from the ordinary transfer through the existing hash bounded by
    ``MAX_SEED``, so a fresh confirmation cannot reuse the ordinary transfer's
    draw even though both stages use the same ``"transfer"`` scenario wording.
    """
    if variant == "confirmation":
        return str(_hash_int(f"transfer:confirmation:decimal_place_value:{seed}") % MAX_SEED)
    return str(seed)


def _generate_decimal_place_value_question(
    spec: ExerciseSpec,
    seed: int,
    *,
    stage: str,
    variant: str = "standard",
):
    """Generate one decimal_place_value question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the fixed
    denominator envelope (exactly 10..100) and the absence of group bounds are
    validated here explicitly — the scenario helper only owns the bounded seed
    and the deterministic question. The context is fixed to the standard
    wording by stage; no alternate context is drawn for this family.
    """
    if isinstance(spec.min_value, bool) or isinstance(spec.max_value, bool):
        raise GraphValidationError(
            "decimal_place_value min_value/max_value must be integers, not booleans"
        )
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
    try:
        return generate_decimal_place_value_scenario(
            _decimal_place_value_seed(seed, variant=variant),
            stage=stage,
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _matrix_entry_seed(seed: int, *, variant: str = "standard") -> str:
    """Bounded generator seed string for one matrix_entry transfer stage.

    The ordinary transfer keeps the plain server seed (the same string the
    standard generator sees). The confirmation transfer is domain-separated
    from the ordinary transfer through the existing hash bounded by
    ``MAX_SEED``, so a fresh confirmation cannot reuse the ordinary transfer's
    draw even though both stages use the same ``"transfer"`` scenario wording.
    """
    if variant == "confirmation":
        return str(_hash_int(f"transfer:confirmation:matrix_entry:{seed}") % MAX_SEED)
    return str(seed)


def _generate_matrix_entry_question(
    spec: ExerciseSpec,
    seed: int,
    *,
    stage: Literal["transfer", "confirmation"],
    variant: str = "standard",
):
    """Generate one matrix_entry question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the fixed
    dimension envelope (exactly 2..3) and the absence of group bounds are
    validated here explicitly — the scenario helper only owns the bounded seed
    and the deterministic question. The context is fixed to the standard
    wording by stage; no alternate context is drawn for this family.
    """
    if (
        not isinstance(spec.min_value, int)
        or isinstance(spec.min_value, bool)
        or not isinstance(spec.max_value, int)
        or isinstance(spec.max_value, bool)
    ):
        raise GraphValidationError(
            "matrix_entry min_value/max_value must be integers, not booleans"
        )
    if spec.min_value != 2:
        raise GraphValidationError(
            "matrix_entry min_value (dimension) must be 2"
        )
    if spec.max_value != 3:
        raise GraphValidationError(
            "matrix_entry max_value (dimension) must be 3"
        )
    if spec.min_groups is not None or spec.max_groups is not None:
        raise GraphValidationError(
            "matrix_entry spec must not carry min_groups/max_groups"
        )
    try:
        return generate_matrix_entry_scenario(
            _matrix_entry_seed(seed, variant=variant),
            stage=stage,
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _matrix_transpose_seed(seed: int, *, variant: str = "standard") -> str:
    """Bounded generator seed string for one matrix_transpose transfer stage.

    The ordinary transfer keeps the plain server seed (the same string the
    standard generator sees). The confirmation transfer is domain-separated
    from the ordinary transfer through the existing hash bounded by
    ``MAX_SEED``, so a fresh confirmation cannot reuse the ordinary transfer's
    draw even though both stages use the same ``"transfer"`` scenario wording.
    """
    if variant == "confirmation":
        return str(_hash_int(f"transfer:confirmation:matrix_transpose:{seed}") % MAX_SEED)
    return str(seed)


def _generate_matrix_transpose_question(
    spec: ExerciseSpec,
    seed: int,
    *,
    stage: Literal["transfer", "confirmation"],
    variant: str = "standard",
):
    """Generate one matrix_transpose question for one checkpoint stage.

    Transfer and confirmation bypass ``generate_question``, so the fixed
    dimension envelope (exactly 2..3) and the absence of group bounds are
    validated here explicitly — the scenario helper only owns the bounded seed
    and the deterministic question. The context is fixed to the standard
    wording by stage; no alternate context is drawn for this family.
    """
    if (
        not isinstance(spec.min_value, int)
        or isinstance(spec.min_value, bool)
        or not isinstance(spec.max_value, int)
        or isinstance(spec.max_value, bool)
    ):
        raise GraphValidationError(
            "matrix_transpose min_value/max_value must be integers, not booleans"
        )
    if spec.min_value != 2:
        raise GraphValidationError(
            "matrix_transpose min_value (dimension) must be 2"
        )
    if spec.max_value != 3:
        raise GraphValidationError(
            "matrix_transpose max_value (dimension) must be 3"
        )
    if spec.min_groups is not None or spec.max_groups is not None:
        raise GraphValidationError(
            "matrix_transpose spec must not carry min_groups/max_groups"
        )
    try:
        return generate_matrix_transpose_scenario(
            _matrix_transpose_seed(seed, variant=variant),
            stage=stage,
        )
    except ValueError as exc:
        raise GraphValidationError(str(exc)) from exc


def _generate_transfer_question(
    spec: ExerciseSpec, seed: int, *, variant: str = "standard"
) -> dict:
    """Genuine contextual transfer question with an independent answer.

    The question transfers the skill from the spec's nominal context (e.g.
    counters) to a fresh scenario (robot parts at a depot / in an assembly
    workshop). It is generated with its own fresh seed and is NOT copied from,
    or flagged within, the regular question set — its answer is derived from
    the transfer scenario itself.

    ``variant`` ("standard" | "confirmation") only diversifies the hash so a
    confirmation's transfer item differs from the original checkpoint's.
    """
    _validate_generation_spec(spec)
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise GraphValidationError("seed must be an integer")
    answer_intent = None
    if spec.family == "count_items":
        h = _hash_int(f"transfer:{variant}:count_items:{seed}")
        span = spec.max_value - spec.min_value + 1
        inventory = spec.min_value + h % span
        spare = 1 + (h >> 8) % _TRANSFER_SPARE_SLOTS
        capacity = inventory + spare
        dots = " ".join("●" for _ in range(inventory))
        prompt = (
            f"A robot parts depot has shelf capacity for {capacity} robot parts. "
            f"The fresh robot parts shipment is being packed: {dots} "
            "How many shelf slots will remain empty after the shipment is packed?"
        )
        value = str(spare)
    elif spec.family == "equal_groups":
        if spec.min_groups is None or spec.max_groups is None:
            raise GraphValidationError(
                "equal_groups spec requires min_groups and max_groups"
            )
        h = _hash_int(f"transfer:{variant}:equal_groups:{seed}")
        span = spec.max_value - spec.min_value + 1
        per_group = spec.min_value + h % span
        group_span = spec.max_groups - spec.min_groups + 1
        groups = spec.min_groups + (h >> 8) % group_span
        total = per_group * groups
        prompt = (
            f"A robot parts workshop packs {total} robot parts into {groups} equal crates. "
            "How many robot parts go into each crate?"
        )
        value = str(per_group)
    elif spec.family == "symbolic_equivalence":
        private_seed = _hash_int(f"transfer:{variant}:{spec.family}:{seed}") % MAX_SEED
        transfer = _symbolic_question_dict(spec, private_seed, prompt_template="transfer")
        prompt = transfer["prompt"]
        value = transfer["answer_value"]
        answer_intent = transfer.get("answer_intent")
    elif spec.family == "determinant_2x2":
        private_seed = _hash_int(f"transfer:{variant}:{spec.family}:{seed}") % MAX_SEED
        transfer = _determinant_question_dict(spec, private_seed, variant="transfer")
        prompt = transfer["prompt"]
        value = transfer["answer_value"]
    elif spec.family == "place_value":
        parts = _generate_place_value_question(
            spec, seed, stage="transfer", variant=variant
        )
        prompt = parts.prompt
        value = parts.answer_literal
    elif spec.family == "fraction_parts":
        parts = _generate_fraction_question(
            spec, seed, stage=f"transfer:{variant}"
        )
        prompt = (
            f"A robot sensor panel has {parts.denominator} equal sensing zones, "
            f"and {parts.numerator} of the zones are active. "
            "What fraction of the panel's sensing zones are active? "
            "Give the exact fraction; an equivalent fraction is accepted."
        )
        value = parts.answer_literal
    elif spec.family == "signed_number_order":
        parts = _generate_signed_number_order_question(
            spec, seed, stage="transfer", variant=variant
        )
        prompt = parts.prompt
        value = parts.smaller_literal
    elif spec.family == "decimal_place_value":
        parts = _generate_decimal_place_value_question(
            spec, seed, stage="transfer", variant=variant
        )
        prompt = parts.prompt
        value = parts.answer_literal
    elif spec.family == "matrix_entry":
        parts = _generate_matrix_entry_question(
            spec, seed, stage="transfer", variant=variant
        )
        prompt = parts.prompt
        value = parts.answer_literal
    elif spec.family == "matrix_transpose":
        parts = _generate_matrix_transpose_question(
            spec, seed, stage="transfer", variant=variant
        )
        prompt = parts.prompt
        value = parts.answer_literal
    else:  # pragma: no cover - _validate_generation_spec guarantees this
        raise GraphValidationError(f"unknown exercise family {spec.family!r}")
    out = {
        "kind": spec.family,
        "prompt": prompt,
        "answer_value": value,
        "seed": seed,
        "application": True,
    }
    if answer_intent is not None:
        out["answer_intent"] = answer_intent
    return out


def _confirmation_context(spec: ExerciseSpec, seed: int) -> str:
    """Alternate context for one confirmation (distinct from the spec context)."""
    h = _hash_int(f"checkpoint-confirmation:context:{spec.family}:{seed}")
    pool = _confirmation_context_pool(spec.family)
    return pool[h % len(pool)]


def _generate_confirmation_question(
    spec: ExerciseSpec, seed: int, context: str
) -> dict:
    """Alternate-context/template question for a confirmation.

    Mirrors the standard generation bounds and determinism but uses the
    alternate context and a different template, so prompts cannot reuse the
    passing checkpoint's wording.
    """
    h = _hash_int(f"checkpoint-confirmation:question:{spec.family}:{context}:{seed}")
    answer_intent = None
    if spec.family == "count_items":
        value = spec.min_value + h % (spec.max_value - spec.min_value + 1)
        dots = " ".join("●" for _ in range(value))
        prompt = f"Count the {context} in this delivery: {dots}"
        value_str = str(value)
    elif spec.family == "equal_groups":
        if spec.min_groups is None or spec.max_groups is None:
            raise GraphValidationError(
                "equal_groups spec requires min_groups and max_groups"
            )
        span = spec.max_value - spec.min_value + 1
        per_group = spec.min_value + h % span
        group_span = spec.max_groups - spec.min_groups + 1
        groups = spec.min_groups + (h >> 8) % group_span
        total = per_group * groups
        prompt = (
            f"A delivery box holds {total} {context}. "
            f"Split them into {groups} equal crates. "
            "How many of them are in each crate?"
        )
        value_str = str(per_group)
    elif spec.family == "symbolic_equivalence":
        question = _symbolic_question_dict(
            spec, seed, prompt_template="confirmation", context=context
        )
        prompt = question["prompt"]
        value_str = question["answer_value"]
        answer_intent = question.get("answer_intent")
    elif spec.family == "determinant_2x2":
        answer_intent = None
        question = _determinant_question_dict(
            spec, seed, variant="confirmation", context=context
        )
        prompt = question["prompt"]
        value_str = question["answer_value"]
    elif spec.family == "place_value":
        parts = _generate_place_value_question(spec, seed, stage="confirmation")
        prompt = parts.prompt
        value_str = parts.answer_literal
    elif spec.family == "fraction_parts":
        parts = _generate_fraction_question(
            spec, seed, stage=_FRACTION_CONFIRMATION_STAGE
        )
        prompt = (
            f"One whole board is a single grid row of {parts.denominator} "
            f"equally sized tiles, and {parts.numerator} of the tiles are marked. "
            "What fraction of the whole board is marked? "
            "Give the exact fraction; an equivalent fraction is accepted."
        )
        value_str = parts.answer_literal
    elif spec.family == "signed_number_order":
        parts = _generate_signed_number_order_question(
            spec, seed, stage="confirmation"
        )
        prompt = parts.prompt
        value_str = parts.smaller_literal
    elif spec.family == "decimal_place_value":
        parts = _generate_decimal_place_value_question(
            spec, seed, stage="confirmation"
        )
        prompt = parts.prompt
        value_str = parts.answer_literal
    elif spec.family == "matrix_entry":
        parts = _generate_matrix_entry_question(
            spec, seed, stage="confirmation"
        )
        prompt = parts.prompt
        value_str = parts.answer_literal
    elif spec.family == "matrix_transpose":
        parts = _generate_matrix_transpose_question(
            spec, seed, stage="confirmation"
        )
        prompt = parts.prompt
        value_str = parts.answer_literal
    else:  # pragma: no cover - validated upstream
        raise GraphValidationError(f"unknown exercise family {spec.family!r}")
    out = {
        "kind": spec.family,
        "prompt": prompt,
        "answer_value": value_str,
        "seed": seed,
        "application": False,
    }
    if answer_intent is not None:
        out["answer_intent"] = answer_intent
    return out


def generate_checkpoint_questions(
    spec: ExerciseSpec,
    total: int = QUESTIONS_PER_CHECKPOINT,
    rng: Callable[[], int] = _server_seed,
    *,
    confirmation: bool = False,
    blocked_prompts: Optional[Sequence[str]] = None,
) -> list[dict]:
    """Generate ``total`` distinct-prompt questions for one checkpoint.

    Deterministic generation logic (server-seeded, never client-seeded) with
    a distinct-prompt guarantee. Questions are returned in position order;
    position 0 is the application item (a genuine contextual transfer
    question with an independent answer).

    For ``confirmation`` the regular questions (positions 1..total-1) use
    alternate contexts/templates and every prompt — including the application
    item — must differ from ``blocked_prompts`` (the passing checkpoint's
    prompts).

    Raises ``CheckpointGenerationError`` if the distinct-prompt guarantee
    cannot be met within a bounded number of attempts.
    """
    _validate_generation_spec(spec)
    if not isinstance(total, int) or total < 2:
        raise CheckpointGenerationError(
            f"checkpoint requires at least 2 questions (got {total!r})"
        )

    blocked = set(blocked_prompts or ())
    seen_prompts: set[str] = set()
    questions: list[dict] = []

    # --- position 0: application item (transfer, independent answer) --------
    attempts = 0
    while True:
        attempts += 1
        if attempts > MAX_GENERATION_ATTEMPTS:
            raise CheckpointGenerationError(
                f"could not generate application question for {spec.family!r} spec "
                f"(after {attempts} attempts)"
            )
        seed = rng()
        transfer = _generate_transfer_question(
            spec, seed, variant="confirmation" if confirmation else "standard"
        )
        if transfer["prompt"] in seen_prompts or transfer["prompt"] in blocked:
            continue
        seen_prompts.add(transfer["prompt"])
        transfer["position"] = 0
        questions.append(transfer)
        break

    # --- remaining questions -------------------------------------------------
    # A confirmation draws one alternate context for the whole checkpoint,
    # selected from a fresh server seed, so the worksheet reads as one
    # coherent scenario (and is never the spec's nominal context).
    context = _confirmation_context(spec, rng()) if confirmation else None

    attempts = 0
    while len(questions) < total:
        attempts += 1
        if attempts > MAX_GENERATION_ATTEMPTS:
            raise CheckpointGenerationError(
                f"could not generate {total} distinct prompts for "
                f"{spec.family!r} spec (after {attempts} attempts)"
            )
        seed = rng()
        if confirmation:
            assert context is not None  # confirmation always draws an alternate context
            question = _generate_confirmation_question(spec, seed, context)
        else:
            generated = generate_question(spec, seed)
            question = {
                "kind": generated.kind,
                "prompt": generated.prompt,
                "answer_value": generated.answer.value,
                "seed": generated.seed,
                "application": False,
            }
            if generated.answer.intent is not None:
                question["answer_intent"] = generated.answer.intent
        if question["prompt"] in seen_prompts or question["prompt"] in blocked:
            continue
        seen_prompts.add(question["prompt"])
        question["position"] = len(questions)
        questions.append(question)

    return questions


def evaluate_checkpoint(
    questions: Sequence[dict],
    answers: Sequence[str],
    min_correct: int = MIN_CORRECT,
) -> dict:
    """Grade one checkpoint's answers (pure, never raises for user input).

    Returns a dict with:
      - ``per_question``: list of ``{position, correct}`` in position order
      - ``score``: count of parseable-and-correct answers
      - ``application_correct``: whether the application item was correct
      - ``passed``: score >= min_correct AND application_correct

    ``answers`` must be the same length as ``questions`` (validated by caller).
    Empty/None/unparseable answers grade as incorrect.
    """
    per_question = []
    correct_count = 0
    application_correct = False
    for question, raw in zip(questions, answers):
        if not isinstance(raw, str) or not raw.strip():
            result = None
            correct = False
        else:
            family = question.get("kind") or ""
            answer_kind = ANSWER_KIND_FOR_FAMILY.get(family)
            if answer_kind is None:
                result = None
                correct = False
            else:
                result = grade_answer_spec(
                    AnswerSpec(
                        kind=answer_kind,
                        value=question["answer_value"],
                        intent=question.get("answer_intent") or ANSWER_INTENT_FOR_FAMILY.get(family),
                    ),
                    raw,
                )
                correct = bool(result is not None and result.correct and result.parsed is not None)
        if correct:
            correct_count += 1
        per_question.append(
            {
                "position": question["position"],
                "correct": correct,
            }
        )
        if question.get("application"):
            application_correct = correct
    passed = correct_count >= min_correct and application_correct
    return {
        "per_question": per_question,
        "score": correct_count,
        "application_correct": application_correct,
        "passed": passed,
    }


def mastered_from_evidence(checkpoint_rows: Sequence[dict]) -> bool:
    """Derive mastery from submitted checkpoint evidence.

    ``checkpoint_rows`` are submitted, passed checkpoints with at least
    ``kind`` ("checkpoint" | "confirmation") and ``submitted_date`` (a UTC
    ``YYYY-MM-DD`` string). Mastery requires:
      - a passing kind='checkpoint' on date D, and
      - a passing kind='confirmation' on a strictly later date > D.
    Anything less fails closed (False).
    """
    checkpoints = [r for r in checkpoint_rows if r.get("kind") == "checkpoint" and r.get("passed")]
    confirmations = [r for r in checkpoint_rows if r.get("kind") == "confirmation" and r.get("passed")]
    for checkpoint in checkpoints:
        for confirmation in confirmations:
            if confirmation.get("submitted_date") and checkpoint.get("submitted_date"):
                if confirmation["submitted_date"] > checkpoint["submitted_date"]:
                    return True
    return False


def submitted_date_from(iso: str) -> str:
    """Extract the UTC date (YYYY-MM-DD) from an ISO-8601 timestamp."""
    return iso[:10] if isinstance(iso, str) and len(iso) >= 10 else ""
