"""CBSE12-MAT-02J dispatch tests: the matrix_transpose family behind the question contract.

RED expectation: ``content.py`` does not register ``matrix_transpose`` yet, so
the family tests below fail on the unknown exercise family; ``graph.py`` does
not accept ``matrix`` as an answer kind either.

Contract under test:

* ``matrix_transpose`` is a supported family and graph question kind whose
  authored answer kind is exactly ``matrix``;
* ``generate_question(spec, seed)`` maps an integer seed through
  ``str(seed)`` to ``generate_matrix_transpose(seed)``, preserving the
  authored plain-text prompt and exact transpose literal under id
  ``q.matrix_transpose.<seed>`` with no answer intent and no extra
  visual/matrix payload;
* the fixed dimension envelope is EXACTLY ``min_value=2, max_value=3``:
  strict non-bool ints, with no group bounds, in both the content spec
  validator and the graph exercise-spec validator;
* ``graph.ANSWER_KINDS`` accepts ``matrix`` and ``ans_ok(value, "matrix")``
  delegates to the bounded exact ``parse_matrix_literal`` parser and then
  enforces the family's authored 2..3 by 2..3 envelope — valid rectangular
  literals inside the envelope pass, while malformed, ragged or out-of-envelope
  literals are rejected as configuration errors, with no evaluation of text;
* a graph question carrying a malformed matrix answer is rejected
  structurally;
* the generated matrix answer grades exactly through ``grade_answer_spec``:
  an exactly equivalent literal is correct, while a wrong entry or the copied
  (untransposed) input is incorrect;
* the existing ``matrix_entry`` family and its exact integer answer kind are
  unchanged.
"""
from fractions import Fraction

import pytest

from mathmentor.content import (
    ANSWER_KIND_FOR_FAMILY,
    SUPPORTED_FAMILIES,
    attach_skill,
    generate_question,
)
from mathmentor.contracts import AnswerSpec, ExerciseSpec, Question
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec
from mathmentor.graph import (
    ANSWER_KINDS,
    QUESTION_KINDS,
    ans_ok,
    validate_graph_structural,
)
from mathmentor.matrix_entry import generate_matrix_entry
from mathmentor.matrix_literal import parse_matrix_literal
from mathmentor.matrix_transpose import (
    MAX_DIMENSION,
    MIN_DIMENSION,
    generate_matrix_transpose,
)

TRANSPOSE_CONTEXT = "matrix transpose"
ENTRY_CONTEXT = "matrix entry lookup"


def _spec(min_value=2, max_value=3, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="matrix_transpose",
        context=TRANSPOSE_CONTEXT,
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


def _entry_spec(min_value=2, max_value=3):
    return ExerciseSpec(
        family="matrix_entry",
        context=ENTRY_CONTEXT,
        min_value=min_value,
        max_value=max_value,
    )


def _graph_spec(family="matrix_transpose", min_value=2, max_value=3,
                min_groups=None, max_groups=None):
    spec = {
        "family": family,
        "context": TRANSPOSE_CONTEXT if family == "matrix_transpose" else ENTRY_CONTEXT,
        "min_value": min_value,
        "max_value": max_value,
    }
    if min_groups is not None:
        spec["min_groups"] = min_groups
    if max_groups is not None:
        spec["max_groups"] = max_groups
    return spec


def _graph(spec=None, *, kind="matrix_transpose", answer_kind="matrix",
           answer_value=None):
    if spec is None:
        spec = _graph_spec()
    if answer_value is None:
        answer_value = generate_matrix_transpose("0").answer_literal
    return {
        "version": 1,
        "profile": {
            "id": "test-profile",
            "name": "Test profile",
            "board": "CBSE",
            "year": 2026,
            "source_url": "https://example.test/syllabus.pdf",
        },
        "strands": [{"id": "algebra", "name": "Algebra"}],
        "skills": [
            {
                "id": "sk.matrix-transpose",
                "title": "Matrix transpose",
                "strand": "algebra",
                "prerequisites": [],
                "status": "playable",
                "exercise_spec": spec,
                "source": None,
            }
        ],
        "questions": [
            {
                "id": "q.matrix_transpose.0",
                "skill_id": "sk.matrix-transpose",
                "kind": kind,
                "prompt": "What is its transpose? Write it without brackets.",
                "answer": {"kind": answer_kind, "value": answer_value},
                "seed": 0,
            }
        ],
        "checkpoints": [
            {
                "id": "ckpt.matrix-transpose",
                "skill_id": "sk.matrix-transpose",
                "question_ids": ["q.matrix_transpose.0"],
                "min_correct": 1,
                "total": 1,
            }
        ],
    }


# --- supported-family registration and exact metadata ------------------------


def test_matrix_transpose_is_a_supported_family_with_exact_matrix_answers():
    assert "matrix_transpose" in SUPPORTED_FAMILIES
    assert "matrix_transpose" in QUESTION_KINDS
    assert ANSWER_KIND_FOR_FAMILY["matrix_transpose"] == "matrix"
    assert "matrix" in ANSWER_KINDS
    assert ANSWER_KINDS.count("matrix") == 1
    assert (MIN_DIMENSION, MAX_DIMENSION) == (2, 3)


def test_graph_validator_accepts_the_exact_dimension_envelope():
    validate_graph_structural(_graph(_graph_spec()))


# --- question shape and determinism ------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 7, 31, 36, 42, 987654])
def test_generate_question_matches_the_generator_exactly(seed):
    parts = generate_matrix_transpose(str(seed))
    question = generate_question(_spec(), seed)
    assert question == Question(
        id=f"q.matrix_transpose.{seed}",
        skill_id="",
        kind="matrix_transpose",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="matrix", value=parts.answer_literal),
        seed=seed,
    )
    assert question.answer.intent is None
    assert not hasattr(question, "visual")
    assert not hasattr(question, "matrix_table")
    assert question == generate_question(_spec(), seed)


def test_known_square_case_keeps_the_original_prompt_and_matrix_answer():
    # Seed 0 draws a 2x2 matrix; its transpose is the exact row/column swap.
    parts = generate_matrix_transpose("0")
    assert (len(parts.entries), len(parts.entries[0])) == (2, 2)
    assert parts.answer_literal == "-2, 0; -1, 0"
    question = generate_question(_spec(), 0)
    assert question.prompt == (
        "A matrix has 2 rows and 2 columns. "
        "Row 1: -2, -1. Row 2: 0, 0. "
        "What is its transpose? Write the transpose with a comma between "
        "columns, a semicolon between rows, and no brackets."
    )
    assert question.prompt == parts.prompt
    assert question.answer == AnswerSpec(kind="matrix", value="-2, 0; -1, 0")
    assert parse_matrix_literal(question.answer.value) == (
        (Fraction(-2), Fraction(0)),
        (Fraction(-1), Fraction(0)),
    )


def test_different_seeds_produce_deterministic_distinct_questions():
    questions = [generate_question(_spec(), seed) for seed in range(12)]
    assert len({question.answer.value for question in questions}) > 1
    assert len({question.prompt for question in questions}) > 1
    assert [generate_question(_spec(), seed) for seed in range(12)] == questions


# --- grading equivalence through the shared dispatcher -----------------------


def test_generated_matrix_answer_grades_exactly_and_accepts_equivalents():
    question = generate_question(_spec(), 0)
    expected = (
        (Fraction(-2), Fraction(0)),
        (Fraction(-1), Fraction(0)),
    )

    exact = grade_answer_spec(question.answer, question.answer.value)
    assert exact.correct is True
    assert exact.status == "correct"
    assert exact.parsed == exact.expected == expected

    # Exact rational spellings of the same cells are equivalent; nothing is
    # rounded or evaluated notionally.
    equivalent = grade_answer_spec(
        question.answer, "-2/1, 0/7; -1.0, 0.00"
    )
    assert equivalent.correct is True
    assert equivalent.parsed == expected


def test_wrong_entry_and_copied_input_are_incorrect_not_unverified():
    question = generate_question(_spec(), 0)
    wrong_entry = grade_answer_spec(question.answer, "-2, 0; -1, 1")
    assert wrong_entry.correct is False
    assert wrong_entry.status == "incorrect"
    assert wrong_entry.parsed == (
        (Fraction(-2), Fraction(0)),
        (Fraction(-1), Fraction(1)),
    )

    # The displayed matrix itself is never its own transpose here.
    copied = grade_answer_spec(question.answer, "-2, -1; 0, 0")
    assert copied.correct is False
    assert copied.status == "incorrect"
    assert copied.parsed == (
        (Fraction(-2), Fraction(-1)),
        (Fraction(0), Fraction(0)),
    )


def test_rectangular_transpose_grades_exactly():
    question = generate_question(_spec(), 42)
    parts = generate_matrix_transpose("42")
    assert (len(parts.entries), len(parts.entries[0])) == (2, 3)
    assert parts.answer_literal == "-5, -9; 2, 0; -3, 7"
    result = grade_answer_spec(
        question.answer, "-5, -9; 2, 0; -3, 7"
    )
    assert result.correct is True
    assert result.parsed == tuple(
        tuple(Fraction(value) for value in row)
        for row in parts.expected_transpose
    )
    # The untransposed source has the other orientation and is wrong.
    source = grade_answer_spec(question.answer, "-5, 2, -3; -9, 0, 7")
    assert source.correct is False
    assert source.status == "incorrect"
    assert "shape" in source.message.lower()


# --- ans_ok(matrix): bounded parser, no notional evaluation ------------------


@pytest.mark.parametrize(
    "value",
    [
        "1, 2; 3, 4",
        " 1 , 2 ; 3 , 4 ",
        "-2, 0; -1, 0",
        "1/1, 2.0; 6/2, 4",
        "0.5, 1/2, 3; 4, 5, 6",
    ],
)
def test_ans_ok_accepts_exact_valid_matrix_literals(value):
    assert ans_ok(value, "matrix") is True


@pytest.mark.parametrize(
    "value",
    [
        None,
        7,
        True,
        1.5,
        [],
        ["1"],
        "",
        " ",
        "1, 2; 3",              # ragged rectangle
        "1, 2; 3, 4; 5",        # ragged rectangle
        "1",                    # 1x1 is grammar-valid but below the envelope
        "1, 2",                 # one row
        "1; 2",                 # one column
        "1, 2, 3",              # three columns, one row
        "1, 2, 3, 4",           # four columns
        "1; 2; 3; 4",           # four rows
        "1, 2, 3, 4; 5, 6, 7, 8; 9, 0, 1, 2",  # over-wide, over 9 cells
        "1/0",                  # zero denominator
        "1e3",                  # no exponent grammar
        "1 + 1",                # never evaluated
        "not a matrix",
        "[1, 2; 3, 4]",
        "1, S3NT1NEL_MARKER",
        "S3NT1NEL_MARKER",
    ],
)
def test_ans_ok_rejects_malformed_rectangular_and_dimension_values(value):
    assert ans_ok(value, "matrix") is False


def test_ans_ok_rejects_grammar_valid_literals_outside_the_2_to_3_envelope():
    # The bounded parser accepts 1..3 rows and columns; the authored matrix
    # answer envelope for this release is exactly 2..3, so degenerate 1xN,
    # Nx1 and 1x1 literals are configuration errors, not valid answer keys.
    for value in ("1", "1, 2", "1; 2", "1, 2, 3"):
        assert parse_matrix_literal(value)
        assert ans_ok(value, "matrix") is False


def test_graph_structural_rejects_malformed_matrix_answer_configuration():
    for value in ("1, 2; 3", "1, 2, 3, 4", "1; 2; 3; 4", "not a matrix"):
        with pytest.raises(GraphValidationError) as excinfo:
            validate_graph_structural(_graph(answer_value=value))
        reason = str(excinfo.value)
        assert "answer.value" in reason, reason
        assert "S3NT1NEL_MARKER" not in reason


def test_graph_structural_rejects_an_unknown_answer_kind():
    with pytest.raises(GraphValidationError) as excinfo:
        validate_graph_structural(_graph(answer_kind="vector", answer_value="1"))
    assert "answer.kind" in str(excinfo.value)


# --- content spec validation: exact envelope, no bools, no group bounds ------


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": 1}, "min_value"),
        ({"min_value": 3}, "min_value"),
        ({"min_value": 2.0}, "min_value"),
        ({"max_value": 2}, "max_value"),
        ({"max_value": 4}, "max_value"),
        ({"max_value": "3"}, "max_value"),
    ],
)
def test_direct_spec_rejects_out_of_envelope_dimensions_for_the_right_reason(
    kwargs, field
):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": True}, "min_value"),
        ({"max_value": False}, "max_value"),
    ],
)
def test_direct_spec_rejects_boolean_bounds_for_the_right_reason(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_groups": 2}, "min_groups"),
        ({"max_groups": 3}, "max_groups"),
    ],
)
def test_direct_spec_rejects_group_bounds_for_the_right_reason(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        generate_question(_spec(**kwargs), 1)
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


# --- graph validator: exact envelope, no bools, no group bounds --------------


@pytest.mark.parametrize(
    "kwargs,field",
    [
        ({"min_value": 1}, "min_value"),
        ({"min_value": 3}, "min_value"),
        ({"min_value": 2.0}, "min_value"),
        ({"max_value": 2}, "max_value"),
        ({"max_value": 4}, "max_value"),
        ({"max_value": "3"}, "max_value"),
        ({"min_value": True}, "min_value"),
        ({"max_value": False}, "max_value"),
        ({"min_groups": 2}, "min_groups"),
        ({"max_groups": 3}, "max_groups"),
    ],
)
def test_graph_validator_rejects_malformed_matrix_transpose_specs(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        validate_graph_structural(_graph(_graph_spec(**kwargs)))
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason


# --- attach_skill preserves the question ------------------------------------


def test_attach_skill_preserves_the_generated_question():
    question = generate_question(_spec(), 42)
    attached = attach_skill(question, "sn.matrix-transpose")
    assert attached == Question(
        id=question.id,
        skill_id="sn.matrix-transpose",
        kind="matrix_transpose",
        prompt=question.prompt,
        answer=question.answer,
        seed=42,
    )
    assert question.skill_id == ""
    assert attached.answer.intent is None


# --- unchanged matrix_entry control -----------------------------------------


def test_matrix_entry_dispatch_control_is_unchanged():
    assert ANSWER_KIND_FOR_FAMILY["matrix_entry"] == "integer"
    parts = generate_matrix_entry("0")
    question = generate_question(_entry_spec(), 0)
    assert question == Question(
        id="q.matrix_entry.0",
        skill_id="",
        kind="matrix_entry",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="integer", value=parts.answer_literal),
        seed=0,
    )
    assert question.answer.intent is None
    assert grade_answer_spec(question.answer, parts.answer_literal).correct is True
    assert (
        grade_answer_spec(question.answer, str(int(parts.answer_literal) + 1)).correct
        is False
    )


def test_matrix_entry_graph_spec_control_is_unchanged():
    validate_graph_structural(
        _graph(
            _graph_spec(family="matrix_entry"),
            kind="matrix_entry",
            answer_kind="integer",
            answer_value="1",
        )
    )
