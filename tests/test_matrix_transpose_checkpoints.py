"""CBSE12-MAT-02M: exact matrix-transpose checkpoint transfer and later confirmation.

Contract under test (before the skill is activated on the learner surface):

* checkpoint validation accepts ``matrix_transpose`` and still rejects unknown
  families;
* every ordinary checkpoint item (positions 1..9) stays on the existing
  ``content.generate_question`` path, with the exact ``matrix`` answer kind;
* the position-0 application item is the original robot experiment
  sensor-by-time transfer from ``generate_matrix_transpose_scenario(stage="transfer")``;
* the later confirmation application item uses the same ``transfer`` stage with
  a domain-separated, bounded integer seed, while its nine regular items use
  the original delivery route table wording from ``stage="confirmation"``;
* grading is exact through the shared matrix grader: equivalent spellings pass,
  wrong orientation is incorrect, invalid grammar is unverified and noncredit;
* the application item is required for a pass, and the public projection
  carries no answer, seed, intent, parsed value or ``transpose_visual``;
* malformed 2..3 dimension specs (non-bool ints only, no group bounds) fail
  with ``GraphValidationError`` on the transfer and confirmation paths;
* matrix_entry and decimal_place_value checkpoint paths keep their behaviour.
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
from mathmentor.matrix_transpose import generate_matrix_transpose
from mathmentor.matrix_transpose_scenarios import generate_matrix_transpose_scenario

CHECKPOINT_QUESTION_KEYS = {
    "position", "kind", "prompt", "answer_value", "seed", "application",
}
PUBLIC_QUESTION_KEYS = {"position", "kind", "prompt", "application"}

ROW_RE = re.compile(r"Row (\d+): ([-0-9, ]+?)\.")


def _spec(**overrides):
    params = {
        "family": "matrix_transpose",
        "context": "matrix transpose",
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


def _equivalent_literal(literal):
    """Spell every integer cell as an exact ``n/1`` fraction."""
    return "; ".join(
        ", ".join(f"{cell}/1" for cell in row.split(", "))
        for row in literal.split("; ")
    )


def _assert_transpose_question(question):
    """Exact checkpoint-question shape and bounded exact matrix answer."""
    assert set(question) == CHECKPOINT_QUESTION_KEYS
    assert question["kind"] == "matrix_transpose"
    assert isinstance(question["seed"], int) and not isinstance(question["seed"], bool)
    assert question["application"] in (True, False)
    assert "answer_intent" not in question
    assert "parsed" not in question
    assert "transpose_visual" not in question
    assert "matrix_table" not in question
    assert "entries" not in question
    rows = question["answer_value"].split("; ")
    assert 2 <= len(rows) <= 3
    widths = set()
    for row in rows:
        cells = row.split(", ")
        assert 2 <= len(cells) <= 3
        widths.add(len(cells))
        for cell in cells:
            value = int(cell)
            assert -9 <= value <= 9
    assert len(widths) == 1


# --- checkpoint validation ---------------------------------------------------


def test_matrix_transpose_family_is_accepted_by_checkpoint_validation():
    cp._validate_generation_spec(_spec())

    with pytest.raises(GraphValidationError, match="unknown exercise family"):
        cp._validate_generation_spec(
            ExerciseSpec(family="quadratic", context="x", min_value=1, max_value=2)
        )


# --- default checkpoint: ten distinct questions, one application ------------


def test_default_checkpoint_has_ten_distinct_transpose_questions():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    assert len(questions) == 10
    assert [q["position"] for q in questions] == list(range(10))
    assert len({q["prompt"] for q in questions}) == 10
    for question in questions:
        _assert_transpose_question(question)
    assert questions[0]["application"] is True
    assert all(q["application"] is False for q in questions[1:])

    # deterministic generation from the same server seeds
    assert questions == generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )


def test_regular_transpose_questions_preserve_standard_generator_items():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions[1:]:
        generated = generate_question(_spec(), question["seed"])
        assert question["prompt"] == generated.prompt
        assert question["answer_value"] == generated.answer.value
        assert question["kind"] == generated.kind
        assert generated.answer.kind == "matrix"
        parts = generate_matrix_transpose(str(question["seed"]))
        assert _printed_rows(question["prompt"]) == list(parts.entries)
        assert question["answer_value"] == parts.answer_literal


def test_application_item_is_robot_sensor_transfer():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    application = questions[0]
    assert application["application"] is True

    parts = generate_matrix_transpose_scenario(
        str(application["seed"]), stage="transfer"
    )
    assert application["prompt"] == parts.prompt
    assert application["answer_value"] == parts.answer_literal
    assert "robot experiment" in application["prompt"]
    assert "sensor" in application["prompt"]
    assert "delivery route" not in application["prompt"]
    assert "A matrix has" not in application["prompt"]
    assert _printed_rows(application["prompt"]) == list(parts.entries)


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
        _assert_transpose_question(question)
    assert confirmation[0]["application"] is True
    assert all(q["application"] is False for q in confirmation[1:])


def test_confirmation_regular_questions_use_route_table_wording():
    confirmation = _confirmation([q["prompt"] for q in _first_checkpoint()])
    for question in confirmation[1:]:
        prompt = question["prompt"]
        assert "delivery route" in prompt
        assert "time slot" in prompt
        assert "robot experiment" not in prompt
        assert "A matrix has" not in prompt
        parts = generate_matrix_transpose_scenario(
            str(question["seed"]), stage="confirmation"
        )
        assert question["prompt"] == parts.prompt
        assert question["answer_value"] == parts.answer_literal
        assert _printed_rows(question["prompt"]) == list(parts.entries)


def test_confirmation_application_item_is_separated_transfer_stage():
    first = _first_checkpoint()
    confirmation = _confirmation([q["prompt"] for q in first])
    ordinary = first[0]
    confirmation_app = confirmation[0]

    ordinary_parts = generate_matrix_transpose_scenario(
        str(ordinary["seed"]), stage="transfer"
    )
    confirmation_seed = cp._matrix_transpose_seed(
        confirmation_app["seed"], variant="confirmation"
    )
    confirmation_parts = generate_matrix_transpose_scenario(
        confirmation_seed, stage="transfer"
    )
    assert ordinary["prompt"] == ordinary_parts.prompt
    assert confirmation_app["prompt"] == confirmation_parts.prompt
    assert confirmation_app["answer_value"] == confirmation_parts.answer_literal

    # the confirmation transfer seed is domain-separated from the ordinary one
    assert confirmation_seed != str(confirmation_app["seed"])
    assert confirmation_seed != str(ordinary["seed"])
    assert ordinary["prompt"] != confirmation_app["prompt"]

    # same sensor transfer wording, not the confirmation route-table wording
    assert "robot experiment" in confirmation_app["prompt"]
    assert "delivery route" not in confirmation_app["prompt"]


def test_confirmation_transfer_seed_is_bounded_and_domain_separated():
    for seed in (501, 1, 12345, 999999):
        ordinary = cp._matrix_transpose_seed(seed, variant="standard")
        confirmation = cp._matrix_transpose_seed(seed, variant="confirmation")

        assert ordinary == str(seed)
        assert confirmation != ordinary
        assert confirmation.isdigit()
        assert 0 <= int(confirmation) < cp.MAX_SEED
        assert confirmation == cp._matrix_transpose_seed(
            seed, variant="confirmation"
        )


def test_checkpoint_transfer_and_confirmation_draws_are_independent():
    # The same caller seed must not produce the same matrix in the two stages.
    pairs = [
        (
            generate_matrix_transpose_scenario(f"checkpoint-{seed}", stage="transfer"),
            generate_matrix_transpose_scenario(f"checkpoint-{seed}", stage="confirmation"),
        )
        for seed in range(40)
    ]
    assert any(
        (transfer.entries, transfer.expected_transpose)
        != (confirmation.entries, confirmation.expected_transpose)
        for transfer, confirmation in pairs
    )


# --- exact matrix grading: equivalence, orientation, invalid grammar --------


def test_exact_answers_and_equivalent_spellings_pass():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions:
        spec = AnswerSpec(kind="matrix", value=question["answer_value"])
        assert spec.intent is None

        exact = grade_answer_spec(spec, question["answer_value"])
        assert exact.correct is True
        assert exact.status == "correct"
        assert exact.parsed is not None

        equivalent = grade_answer_spec(spec, _equivalent_literal(question["answer_value"]))
        assert equivalent.correct is True
        assert equivalent.parsed == exact.expected


def test_wrong_orientation_is_incorrect_and_noncredit_invalid_grammar_is_unverified():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions:
        spec = AnswerSpec(kind="matrix", value=question["answer_value"])

        # The displayed (untransposed) matrix is never the right answer: the
        # generator never emits a symmetric source, and rectangular sources
        # have the wrong shape entirely.
        source = "; ".join(
            ", ".join(str(value) for value in row)
            for row in _printed_rows(question["prompt"])
        )
        wrong = grade_answer_spec(spec, source)
        assert wrong.correct is False
        assert wrong.status == "incorrect"

        # Invalid grammar is unverified, never a correct verdict.
        unverified = grade_answer_spec(spec, "not a matrix")
        assert unverified.correct is False
        assert unverified.status == "unverified"
        assert unverified.parsed is None

    # Unverified/noncredit in the shared checkpoint check.
    answers = [q["answer_value"] for q in questions]
    answers[1] = "not a matrix"
    result = evaluate_checkpoint(questions, answers)
    assert result["per_question"][1]["correct"] is False
    assert result["score"] == 9
    assert result["application_correct"] is True


def test_exact_application_item_is_required_for_a_pass():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    exact = [q["answer_value"] for q in questions]
    result = evaluate_checkpoint(questions, exact)
    assert result["score"] == 10
    assert result["application_correct"] is True
    assert result["passed"] is True

    answers = list(exact)
    answers[1] = "0, 0; 0, 0"
    result = evaluate_checkpoint(questions, answers)
    assert result["score"] == 9
    assert result["application_correct"] is True
    assert result["passed"] is True

    answers = list(exact)
    answers[0] = "0, 0; 0, 0"
    result = evaluate_checkpoint(questions, answers)
    assert result["score"] == 9
    assert result["application_correct"] is False
    assert result["passed"] is False


# --- public projection: no answer, seed, intent, parsed or transpose_visual --


def test_public_projection_carries_no_answer_seed_intent_parsed_or_visual():
    questions = generate_checkpoint_questions(
        _spec(), total=QUESTIONS_PER_CHECKPOINT, rng=_deterministic_rng(100)
    )
    for question in questions:
        public = {key: question[key] for key in PUBLIC_QUESTION_KEYS}
        assert set(public) == PUBLIC_QUESTION_KEYS
        dumped = json.dumps(public, sort_keys=True)
        for marker in (
            "answer_value", "answer_intent", "seed", "parsed",
            "transpose_visual", "matrix_table", "entries",
        ):
            assert marker not in dumped
        # the internal server record keeps only the private/internal keys
        assert set(question) == CHECKPOINT_QUESTION_KEYS
        for marker in ("answer_intent", "parsed", "transpose_visual", "matrix_table", "entries"):
            assert marker not in question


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
def test_malformed_transpose_bounds_are_rejected_on_transfer_and_confirmation(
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
        ExerciseSpec(family="matrix_entry", context="matrix entry lookup",
                    min_value=2, max_value=3),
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
