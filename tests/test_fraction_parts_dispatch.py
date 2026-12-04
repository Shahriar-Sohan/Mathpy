"""FOUND-01B dispatch tests: the fraction_parts family behind the question contract.

Covers:
* ``generate_question`` / ``generate_variants`` shape, exact prompt, stable id
  and determinism for normal bounded integer seeds, delegating to the
  FOUND-01A ``generate_fraction_parts`` generator;
* exact-equivalent grading through the shared ``AnswerSpec`` dispatch;
* strict direct-spec validation (bool/denominator bounds 2..12, min > max,
  any min_groups/max_groups);
* the same strict validation in the curriculum-graph parser, plus a synthetic
  graph that declares a fraction_parts playable skill and an authored
  fraction_parts question;
* the existing default graph still loading unchanged under the widened family
  whitelist, and the older families staying deterministic.
"""
import json
import tempfile

import pytest

from mathmentor.contracts import AnswerSpec, ExerciseSpec, Question
from mathmentor.content import (
    ANSWER_KIND_FOR_FAMILY,
    SUPPORTED_FAMILIES,
    generate_question,
    generate_variants,
)
from mathmentor.errors import GraphValidationError
from mathmentor.fraction_parts import generate_fraction_parts
from mathmentor.grading import grade_answer_spec
from mathmentor.graph import (
    QUESTION_KINDS,
    load_graph,
    validate_graph_semantic,
    validate_graph_structural,
)
from mathmentor.manifest import load_default_graph


def _spec(min_value=2, max_value=12, min_groups=None, max_groups=None):
    return ExerciseSpec(
        family="fraction_parts",
        context="fraction strip",
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


# --- supported-family registration -----------------------------------------

def test_fraction_parts_is_a_supported_family_and_question_kind():
    assert "fraction_parts" in SUPPORTED_FAMILIES
    assert "fraction_parts" in QUESTION_KINDS
    assert ANSWER_KIND_FOR_FAMILY["fraction_parts"] == "fraction"


# --- question shape and determinism ----------------------------------------

@pytest.mark.parametrize("seed", [0, 1, 7, 42, 987654])
def test_generate_question_matches_the_generator_exactly(seed):
    parts = generate_fraction_parts(str(seed), 2, 12)
    question = generate_question(_spec(), seed)
    assert question == Question(
        id=f"q.fraction_parts.{seed}",
        skill_id="",
        kind="fraction_parts",
        prompt=parts.prompt,
        answer=AnswerSpec(kind="fraction", value=parts.answer_literal),
        seed=seed,
    )
    assert question.answer.intent is None


@pytest.mark.parametrize("seed", [0, 3, 11])
def test_generate_question_is_deterministic(seed):
    spec = _spec()
    first = generate_question(spec, seed)
    second = generate_question(spec, seed)
    assert first == second
    assert first.prompt == second.prompt
    assert first.answer.value == second.answer.value


def test_generate_variants_are_deterministic_and_ordered():
    spec = _spec()
    seeds = [1, 2, 3, 4]
    first = generate_variants(spec, seeds)
    second = generate_variants(spec, seeds)
    assert first == second
    assert [q.id for q in first] == [f"q.fraction_parts.{s}" for s in seeds]
    assert [q.seed for q in first] == seeds


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 12), (5, 9), (12, 12)])
def test_question_answer_stays_within_spec_denominator_bounds(min_d, max_d):
    spec = _spec(min_value=min_d, max_value=max_d)
    for seed in range(30):
        question = generate_question(spec, seed)
        parts = generate_fraction_parts(str(seed), min_d, max_d)
        assert question.answer.value == parts.answer_literal
        numerator, denominator = question.answer.value.split("/")
        assert min_d <= int(denominator) <= max_d
        assert 1 <= int(numerator) < int(denominator)


def test_question_does_not_expose_the_raw_answer_literal_in_its_prompt():
    question = generate_question(_spec(), 3)
    parts = generate_fraction_parts("3", 2, 12)
    assert question.answer.value == parts.answer_literal
    assert parts.answer_literal not in question.prompt
    assert set(question.__dict__) == {
        "id", "skill_id", "kind", "prompt", "answer", "seed",
    }


# --- exact-equivalent grading ----------------------------------------------

@pytest.mark.parametrize("seed", [0, 1, 7, 42])
def test_exact_and_equivalent_fractions_grade_correct(seed):
    question = generate_question(_spec(), seed)
    parts = generate_fraction_parts(str(seed), 2, 12)
    assert grade_answer_spec(question.answer, question.answer.value).correct is True
    equivalent = f"{parts.numerator * 3}/{parts.denominator * 3}"
    assert grade_answer_spec(question.answer, equivalent).correct is True


def test_wrong_fraction_does_not_grade_correct():
    question = generate_question(_spec(), 1)
    parts = generate_fraction_parts("1", 2, 12)
    wrong_numerator = 2 if parts.numerator == 1 else 1
    assert grade_answer_spec(question.answer, f"{wrong_numerator}/{parts.denominator}").correct is False


# --- direct spec validation ------------------------------------------------

@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_value": True, "max_value": 12},
        {"min_value": 2, "max_value": False},
        {"min_value": 1, "max_value": 12},
        {"min_value": 2, "max_value": 13},
        {"min_value": 0, "max_value": 12},
        {"min_value": 5, "max_value": 4},
        {"min_value": 2, "max_value": 12, "min_groups": 2},
        {"min_value": 2, "max_value": 12, "max_groups": 3},
        {"min_value": 2, "max_value": 12, "min_groups": 2, "max_groups": 3},
    ],
)
def test_direct_spec_rejects_invalid_fraction_parts_bounds(kwargs):
    spec = _spec(**kwargs)
    with pytest.raises(GraphValidationError):
        generate_question(spec, 1)
    with pytest.raises(GraphValidationError):
        generate_variants(spec, [1])


# --- synthetic graph parsing ----------------------------------------------

def _fraction_graph_dict():
    return {
        "version": 1,
        "profile": {
            "id": "test-profile",
            "name": "Test profile",
            "board": "CBSE",
            "year": 2026,
            "source_url": "https://example.test/syllabus.pdf",
        },
        "strands": [
            {"id": "number-foundations", "name": "Number foundations"},
        ],
        "skills": [
            {
                "id": "sn.fraction-parts",
                "title": "Fractions as equal parts",
                "strand": "number-foundations",
                "prerequisites": [],
                "status": "playable",
                "exercise_spec": {
                    "family": "fraction_parts",
                    "context": "fraction strip",
                    "min_value": 2,
                    "max_value": 12,
                },
                "source": None,
            },
        ],
        "questions": [
            {
                "id": "q.fraction_parts.1",
                "skill_id": "sn.fraction-parts",
                "kind": "fraction_parts",
                "prompt": "One whole strip is split into 4 equal sections.",
                "answer": {"kind": "fraction", "value": "3/4"},
                "seed": 1,
            },
        ],
        "checkpoints": [
            {
                "id": "ckpt.fraction-parts",
                "skill_id": "sn.fraction-parts",
                "question_ids": ["q.fraction_parts.1"],
                "min_correct": 1,
                "total": 1,
            },
        ],
    }


def _write_tmp(graph_dict):
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    )
    json.dump(graph_dict, tmp)
    tmp.close()
    return tmp.name


def test_synthetic_graph_declares_fraction_parts_and_loads():
    raw = _fraction_graph_dict()
    validate_graph_structural(raw)
    validate_graph_semantic(raw)
    graph = load_graph(_write_tmp(raw))
    spec = graph.skills["sn.fraction-parts"].exercise_spec
    assert spec is not None
    assert spec.family == "fraction_parts"
    assert (spec.min_value, spec.max_value) == (2, 12)
    assert spec.min_groups is None and spec.max_groups is None
    authored = graph.questions["q.fraction_parts.1"]
    assert authored.kind == "fraction_parts"
    assert authored.answer.kind == "fraction"
    assert grade_answer_spec(authored.answer, "6/8").correct is True


@pytest.mark.parametrize(
    "mutation",
    [
        {"min_value": True},
        {"max_value": False},
        {"min_value": 1},
        {"max_value": 13},
        {"min_value": 0},
        {"min_value": 5, "max_value": 4},
        {"min_groups": 2},
        {"max_groups": 3},
        {"min_groups": 2, "max_groups": 3},
    ],
)
def test_synthetic_graph_rejects_invalid_fraction_parts_spec(mutation):
    raw = _fraction_graph_dict()
    raw["skills"][0]["exercise_spec"].update(mutation)
    with pytest.raises(GraphValidationError):
        validate_graph_structural(raw)


# --- existing behaviour stays intact ---------------------------------------

def test_default_graph_still_loads_unchanged():
    graph = load_default_graph()
    assert graph.version >= 1
    assert graph.skills
    assert all(
        skill.exercise_spec is None or skill.exercise_spec.family in SUPPORTED_FAMILIES
        for skill in graph.skills.values()
    )


@pytest.mark.parametrize(
    "spec",
    [
        ExerciseSpec("count_items", "counters", 2, 20),
        ExerciseSpec("equal_groups", "counters", 2, 9, 2, 5),
        ExerciseSpec("symbolic_equivalence", "algebraic expression", 2, 3),
        ExerciseSpec("determinant_2x2", "2x2 matrix", 1, 9),
    ],
)
def test_existing_generator_families_remain_deterministic(spec):
    seeds = [1, 2, 3]
    first = generate_variants(spec, seeds)
    second = generate_variants(spec, seeds)
    assert first == second
    for seed, question in zip(seeds, first):
        assert question.id == f"q.{spec.family}.{seed}"
        assert question.kind == spec.family
