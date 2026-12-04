"""CBSE12-MAT-01G: exact matrix-entry checkpoint transfer and later confirmation.

Contract under test (before the skill is activated on the learner surface):

* checkpoint validation accepts ``matrix_entry`` and still rejects unknown
  families;
* every ordinary checkpoint item (positions 1..9) stays on the existing
  ``content.generate_question`` path, with the exact integer answer kind;
* the position-0 application item is the original robot height-map transfer
  from ``generate_matrix_entry_scenario(stage="transfer")``;
* the later confirmation application item uses the same ``transfer`` stage
  with a domain-separated, bounded integer seed, while its nine regular items
  use the original image-filter wording from ``stage="confirmation"``;
* every prompt prints the whole matrix row by row, the answer is the exact
  printed entry at the stated one-based position, and grading is exact;
* the application item is required for a pass, and the public projection
  carries no answer value, seed, intent or ``matrix_table``;
* malformed 2..3 dimension specs (non-bool ints only, no group bounds) fail
  with ``GraphValidationError`` on the transfer and confirmation paths;
* other checkpoint families keep their existing behaviour.
"""
import json
import re

import pytest

from mathmentor import checkpoints as cp
from mathmentor.checkpoints import (
    QUESTIONS_PER_CHECKPOINT,
    evaluate_checkpoint,
    generate_checkpoint_questions,
)
from mathmentor.content import generate_question
from mathmentor.contracts import AnswerSpec, ExerciseSpec
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec
from mathmentor.matrix_entry import generate_matrix_entry
from mathmentor.matrix_entry_scenarios import generate_matrix_entry_scenario

CHECKPOINT_QUESTION_KEYS = {
    "position", "kind", "prompt", "answer_value", "seed", "application",
}
PUBLIC_QUESTION_KEYS = {"position", "kind", "prompt", "application"}

INTEGER_RE = re.compile(r"^-?[0-9]+$")
ROW_RE = re.compile(r"Row (\d+): \[([^\]]*)\]")


def _spec(**overrides):
    params = {
        "family": "matrix_entry",
        "context": "matrix entry lookup",
        "min_value": 2,
        "max_value": 3,
    }
    params.update(overrides)
    return ExerciseSpec(**params)


def _deterministic_rng(seed_start):
    counter = {"n": seed_start}

    def rng():
        counter["n"] += 1
        return counter["n"]

    return rng


def _printed_rows(prompt):
    """Every labelled matrix row printed in the prompt, in order."""
    return [
        tuple(int(value) for value in match.group(2).split(", "))
        for match in ROW_RE.finditer(prompt)
    ]


def _assert_matrix_question(question):
    """Exact checkpoint-question shape and bounded exact-integer answer."""
    assert set(question) == CHECKPOINT_QUESTION_KEYS
    assert question["kind"] == "matrix_entry"
    assert isinstance(question["seed"], int) and not isinstance(question["seed"], bool)
    assert question["application"] in (True, False)
    assert "answer_intent" not in question
    assert "matrix_table" not in question
    assert "entries" not in question
    assert INTEGER_RE.fullmatch(question["answer_value"]), question["answer_value"]
    assert -9 <= int(question["answer_value"]) <= 9


def _assert_printed_matrix(question, entries, row, column):
    """The prompt prints the exact matrix and the answer is its stated entry."""
    rows = _printed_rows(question["prompt"])
    assert rows == list(entries)
    assert 2 <= len(rows) <= 3
    assert 2 <= len(rows[0]) <= 3
    assert all(len(values) == len(rows[0]) for values in rows)
    assert all(-9 <= value <= 9 for values in rows for value in values)
    # The generator's own contract: at least one zero and one negative.
    flat = [value for values in rows for value in values]
    assert 0 in flat
    assert any(value < 0 for value in flat)
    assert 1 <= row <= len(rows)
    assert 1 <= column <= len(rows[0])
    assert question["answer_value"] == str(rows[row - 1][column - 1])
    assert f"row {row}, column {column}?" in question["prompt"]


# --- checkpoint validation ---------------------------------------------------


def test_matrix_entry_family_is_accepted_by_checkpoint_validation():
    cp._validate_generation_spec(_spec())

    with pytest.raises(GraphValidationError, match="unknown exercise family"):
        cp._validate_generation_spec(
            ExerciseSpec(family="quadratic", context="x", min_value=1, max_value=2)
        )


# --- default checkpoint: ten distinct questions, one application ------------


def test_default_checkpoint_has_ten_distinct_matrix_questions():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    assert len(questions) == 10
    assert [q["position"] for q in questions] == list(range(10))
    assert len({q["prompt"] for q in questions}) == 10
    for question in questions:
        _assert_matrix_question(question)
    assert questions[0]["application"] is True
    assert all(q["application"] is False for q in questions[1:])

    # deterministic generation from the same server seeds
    assert questions == generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )


def test_regular_matrix_questions_preserve_standard_generator_items():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions[1:]:
        generated = generate_question(_spec(), question["seed"])
        assert question["prompt"] == generated.prompt
        assert question["answer_value"] == generated.answer.value
        assert question["kind"] == generated.kind
        assert generated.answer.kind == "integer"
        parts = generate_matrix_entry(str(question["seed"]))
        _assert_printed_matrix(
            question, parts.entries, parts.row, parts.column
        )


def test_application_item_is_robot_height_map_transfer():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    application = questions[0]
    assert application["application"] is True

    parts = generate_matrix_entry_scenario(
        str(application["seed"]), stage="transfer"
    )
    assert application["prompt"] == parts.prompt
    assert application["answer_value"] == parts.answer_literal
    assert "robot's height-map grid" in application["prompt"]
    assert "signed height offsets" in application["prompt"]
    assert "image filter" not in application["prompt"]
    assert "A matrix has" not in application["prompt"]
    _assert_printed_matrix(application, parts.entries, parts.row, parts.column)


# --- later confirmation: alternate stage, blocked prompts -------------------


def _first_checkpoint():
    return generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )


def _confirmation(blocked_prompts):
    return generate_checkpoint_questions(
        _spec(),
        total=QUESTIONS_PER_CHECKPOINT,
        rng=_deterministic_rng(500),
        confirmation=True,
        blocked_prompts=blocked_prompts,
    )


def test_confirmation_has_ten_distinct_questions_disjoint_from_blocked():
    first = _first_checkpoint()
    blocked = [q["prompt"] for q in first]
    confirmation = _confirmation(blocked)

    assert len(confirmation) == 10
    assert [q["position"] for q in confirmation] == list(range(10))
    assert len({q["prompt"] for q in confirmation}) == 10
    assert {q["prompt"] for q in confirmation}.isdisjoint(blocked)
    for question in confirmation:
        _assert_matrix_question(question)
    assert confirmation[0]["application"] is True
    assert all(q["application"] is False for q in confirmation[1:])


def test_confirmation_regular_questions_use_image_filter_wording():
    confirmation = _confirmation([q["prompt"] for q in _first_checkpoint()])
    for question in confirmation[1:]:
        prompt = question["prompt"]
        assert "image filter" in prompt
        assert "signed brightness adjustments" in prompt
        assert "robot's height-map grid" not in prompt
        assert "A matrix has" not in prompt
        parts = generate_matrix_entry_scenario(
            str(question["seed"]), stage="confirmation"
        )
        assert question["prompt"] == parts.prompt
        assert question["answer_value"] == parts.answer_literal
        _assert_printed_matrix(question, parts.entries, parts.row, parts.column)


def test_confirmation_application_item_is_separated_transfer_stage():
    first = _first_checkpoint()
    confirmation = _confirmation([q["prompt"] for q in first])
    ordinary = first[0]
    confirmation_app = confirmation[0]

    ordinary_parts = generate_matrix_entry_scenario(
        str(ordinary["seed"]), stage="transfer"
    )
    confirmation_seed = cp._matrix_entry_seed(
        confirmation_app["seed"], variant="confirmation"
    )
    confirmation_parts = generate_matrix_entry_scenario(
        confirmation_seed, stage="transfer"
    )
    assert ordinary["prompt"] == ordinary_parts.prompt
    assert confirmation_app["prompt"] == confirmation_parts.prompt
    assert confirmation_app["answer_value"] == confirmation_parts.answer_literal

    # the confirmation transfer seed is domain-separated from the ordinary one
    assert confirmation_seed != str(confirmation_app["seed"])
    assert confirmation_seed != str(ordinary["seed"])
    assert ordinary["prompt"] != confirmation_app["prompt"]

    # same robot height-map wording, not the confirmation image-filter wording
    assert "robot's height-map grid" in confirmation_app["prompt"]
    assert "image filter" not in confirmation_app["prompt"]


def test_confirmation_transfer_seed_is_bounded_and_domain_separated():
    for seed in (501, 1, 12345, 999999):
        ordinary = cp._matrix_entry_seed(seed, variant="standard")
        confirmation = cp._matrix_entry_seed(seed, variant="confirmation")

        assert ordinary == str(seed)
        assert confirmation != ordinary
        assert confirmation.isdigit()
        assert 0 <= int(confirmation) < cp.MAX_SEED
        assert confirmation == cp._matrix_entry_seed(
            seed, variant="confirmation"
        )


def test_checkpoint_transfer_and_confirmation_draws_are_independent():
    # The same integer seed must not produce the same matrix in the two stages.
    pairs = [
        (
            generate_matrix_entry_scenario(f"checkpoint-{seed}", stage="transfer"),
            generate_matrix_entry_scenario(f"checkpoint-{seed}", stage="confirmation"),
        )
        for seed in range(40)
    ]
    assert any(
        (transfer.entries, transfer.row, transfer.column)
        != (confirmation.entries, confirmation.row, confirmation.column)
        for transfer, confirmation in pairs
    )


# --- exact integer grading and required application -------------------------


def test_exact_integer_answers_pass_shared_checkpoint_check():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    exact = [q["answer_value"] for q in questions]
    result = evaluate_checkpoint(questions, exact)
    assert result["score"] == 10
    assert result["application_correct"] is True
    assert result["passed"] is True
    assert all(entry["correct"] is True for entry in result["per_question"])

    for question in questions:
        answer = AnswerSpec(kind="integer", value=question["answer_value"])
        assert answer.intent is None
        assert grade_answer_spec(answer, question["answer_value"]).correct is True


def test_wrong_application_item_fails_even_with_nine_correct():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    exact = [q["answer_value"] for q in questions]

    answers = list(exact)
    answers[1] = str(int(exact[1]) + 1)
    result = evaluate_checkpoint(questions, answers)
    assert result["score"] == 9
    assert result["application_correct"] is True
    assert result["passed"] is True

    answers = list(exact)
    answers[0] = str(int(exact[0]) + 1)
    result = evaluate_checkpoint(questions, answers)
    assert result["score"] == 9
    assert result["application_correct"] is False
    assert result["passed"] is False


# --- public projection: no answer, seed, intent or matrix_table -------------


def test_public_projection_carries_no_answer_seed_intent_or_matrix_table():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions:
        public = {key: question[key] for key in PUBLIC_QUESTION_KEYS}
        assert set(public) == PUBLIC_QUESTION_KEYS
        dumped = json.dumps(public, sort_keys=True)
        assert "answer_value" not in dumped
        assert "seed" not in dumped
        assert "answer_intent" not in dumped
        assert "matrix_table" not in dumped
        assert "matrix_table" not in question


# --- malformed spec bounds on transfer and confirmation ---------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_value": 1},
        {"min_value": 3},
        {"min_value": 2.0},
        {"min_value": "2"},
        {"max_value": 2},
        {"max_value": 4},
        {"max_value": 3.0},
        {"max_value": "3"},
        {"min_value": True},
        {"max_value": False},
        {"min_groups": 2},
        {"max_groups": 3},
        {"min_groups": 2, "max_groups": 3},
    ],
)
def test_malformed_matrix_bounds_are_rejected_on_transfer_and_confirmation(
    overrides,
):
    spec = _spec(**overrides)

    with pytest.raises(GraphValidationError):
        cp._generate_transfer_question(spec, 5)
    with pytest.raises(GraphValidationError):
        cp._generate_confirmation_question(spec, 5, "unused-context")
    with pytest.raises(GraphValidationError):
        generate_checkpoint_questions(spec, total=2, rng=_deterministic_rng(1))


# --- other families keep their existing path --------------------------------


@pytest.mark.parametrize(
    "spec",
    [
        ExerciseSpec(family="count_items", context="counters", min_value=2, max_value=20),
        ExerciseSpec(
            family="equal_groups", context="counters",
            min_value=2, max_value=9, min_groups=2, max_groups=5,
        ),
        ExerciseSpec(
            family="decimal_place_value", context="tenths and hundredths",
            min_value=10, max_value=100,
        ),
    ],
)
def test_other_checkpoint_families_still_use_standard_generator(spec):
    questions = generate_checkpoint_questions(
        spec, total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    assert len(questions) == 10
    for question in questions[1:]:
        generated = generate_question(spec, question["seed"])
        assert question["prompt"] == generated.prompt
        assert question["answer_value"] == generated.answer.value
        assert question["kind"] == generated.kind
