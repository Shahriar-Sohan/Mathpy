"""CBSE12-MAT-01E dispatch tests: the matrix_entry family behind the question contract.

RED expectation: ``content.py`` does not register ``matrix_entry`` yet, so the
tests below fail on the unknown exercise family.

Contract under test:

* ``matrix_entry`` is a supported family and graph question kind whose answer
  kind is exact ``integer``;
* ``generate_question`` maps an integer seed through ``str(seed)`` to
  ``generate_matrix_entry(seed)``, preserving the authored plain-text prompt
  and exact entry literal under id ``q.matrix_entry.<seed>`` with no answer
  intent and no extra visual/matrix payload;
* the fixed dimension envelope is EXACTLY ``min_value=2, max_value=3``:
  strict non-bool ints, with no group bounds, in both the content spec
  validator and the graph exercise-spec validator;
* ``attach_skill`` preserves the generated question.
"""
import pytest

from mathmentor.contracts import AnswerSpec, ExerciseSpec, Question
from mathmentor.content import (
    ANSWER_KIND_FOR_FAMILY,
    SUPPORTED_FAMILIES,
    attach_skill,
    generate_question,
)
from mathmentor.errors import GraphValidationError
from mathmentor.grading import grade_answer_spec
from mathmentor.graph import QUESTION_KINDS, validate_graph_structural
from mathmentor.matrix_entry import generate_matrix_entry


def _spec(min_value=2, max_value=3, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="matrix_entry",
        context="matrix entry lookup",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


def _graph(spec):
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
                "id": "sk.matrix-entry",
                "title": "Matrix entry lookup",
                "strand": "algebra",
                "prerequisites": [],
                "status": "playable",
                "exercise_spec": spec,
                "source": None,
            }
        ],
        "questions": [
            {
                "id": "q.matrix_entry.0",
                "skill_id": "sk.matrix-entry",
                "kind": "matrix_entry",
                "prompt": "What is the entry in row 1, column 1? Give the exact integer.",
                "answer": {"kind": "integer", "value": "1"},
                "seed": 0,
            }
        ],
        "checkpoints": [],
    }


def _graph_spec(min_value=2, max_value=3, min_groups=None, max_groups=None):
    spec = {
        "family": "matrix_entry",
        "context": "matrix entry lookup",
        "min_value": min_value,
        "max_value": max_value,
    }
    if min_groups is not None:
        spec["min_groups"] = min_groups
    if max_groups is not None:
        spec["max_groups"] = max_groups
    return spec


# --- supported-family registration -------------------------------------------


def test_matrix_entry_is_a_supported_family_with_exact_integer_answers():
    assert "matrix_entry" in SUPPORTED_FAMILIES
    assert "matrix_entry" in QUESTION_KINDS
    assert ANSWER_KIND_FOR_FAMILY["matrix_entry"] == "integer"


def test_graph_validator_accepts_the_exact_dimension_envelope():
    validate_graph_structural(_graph(_graph_spec()))


# --- question shape and determinism ------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 7, 31, 36, 42, 987654])
def test_generate_question_matches_the_generator_exactly(seed):
    parts = generate_matrix_entry(str(seed))
    question = generate_question(_spec(), seed)
    assert question == Question(
        id=f"q.matrix_entry.{seed}",
        skill_id="",
        kind="matrix_entry",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="integer", value=parts.answer_literal),
        seed=seed,
    )
    assert question.answer.intent is None
    assert not hasattr(question, "visual")
    assert not hasattr(question, "matrix_table")
    assert question == generate_question(_spec(), seed)


# --- representative exact cases: rectangular, zero, negative ------------------


def test_known_rectangular_case_keeps_the_original_prompt_and_integer_answer():
    # Seed 0 draws a 2x3 matrix; the top-left entry is 1.
    parts = generate_matrix_entry("0")
    assert (len(parts.entries), len(parts.entries[0])) == (2, 3)
    assert (parts.row, parts.column, parts.answer_literal) == (1, 1, "1")
    question = generate_question(_spec(), 0)
    assert question.prompt == (
        "A matrix has 2 rows and 3 columns. "
        "Row 1: [1, 0, 2]. Row 2: [-7, -9, -6]. "
        "Rows are numbered from 1 starting at the top, and columns are "
        "numbered from 1 starting at the left. "
        "What is the entry in row 1, column 1? Give the exact integer."
    )
    assert question.answer == AnswerSpec(kind="integer", value="1")
    assert grade_answer_spec(question.answer, "1").correct is True
    assert grade_answer_spec(question.answer, "2").correct is False


def test_known_zero_entry_grades_exactly():
    # Seed 3 draws a 2x3 matrix whose row 2, column 2 entry is 0.
    parts = generate_matrix_entry("3")
    assert (parts.row, parts.column, parts.answer_literal) == (2, 2, "0")
    question = generate_question(_spec(), 3)
    assert question.answer == AnswerSpec(kind="integer", value="0")
    result = grade_answer_spec(question.answer, "0")
    assert result.correct is True
    assert result.parsed == 0
    assert result.expected == 0
    for wrong in ("1", "-1"):
        assert grade_answer_spec(question.answer, wrong).correct is False


def test_known_negative_entry_grades_exactly():
    # Seed 2 draws a 3x3 matrix whose row 2, column 3 entry is -6.
    parts = generate_matrix_entry("2")
    assert (parts.row, parts.column, parts.answer_literal) == (2, 3, "-6")
    question = generate_question(_spec(), 2)
    assert question.answer == AnswerSpec(kind="integer", value="-6")
    result = grade_answer_spec(question.answer, "-6")
    assert result.correct is True
    assert result.parsed == -6
    assert result.expected == -6
    for wrong in ("-5", "6"):
        assert grade_answer_spec(question.answer, wrong).correct is False


# --- attach_skill preserves the question --------------------------------------


def test_attach_skill_preserves_the_generated_question():
    question = generate_question(_spec(), 42)
    attached = attach_skill(question, "sn.matrix-entry")
    assert attached == Question(
        id=question.id,
        skill_id="sn.matrix-entry",
        kind="matrix_entry",
        prompt=question.prompt,
        answer=question.answer,
        seed=42,
    )
    assert question.skill_id == ""
    assert attached.answer.intent is None


# --- content spec validation: exact envelope, no bools, no group bounds -------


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


# --- graph validator: exact envelope, no bools, no group bounds ---------------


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
def test_graph_validator_rejects_malformed_matrix_entry_specs(kwargs, field):
    with pytest.raises(GraphValidationError) as excinfo:
        validate_graph_structural(_graph(_graph_spec(**kwargs)))
    reason = str(excinfo.value)
    assert "unknown exercise family" not in reason, reason
    assert field in reason, reason
