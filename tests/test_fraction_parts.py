"""TDD tests for FOUND-01A: original shaded-strip fraction generator.

Contract under test: ``generate_fraction_parts(seed, min_denominator,
max_denominator)`` returns a frozen ``FractionParts`` describing one whole
strip split into ``d`` equal sections with ``n`` shaded. The exact answer is
the unreduced literal ``n/d``; equivalent fractions are accepted by the
existing public exact grader.
"""
from dataclasses import FrozenInstanceError, is_dataclass

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.fraction_parts import FractionParts, generate_fraction_parts
from mathmentor.grading import grade_answer_spec

# (seed, min_denominator, max_denominator, expected numerator, expected denominator)
PINNED_TABLE = [
    ("s01", 2, 12, 3, 4),
    ("s02", 2, 12, 3, 5),
    ("s03", 2, 12, 2, 3),
    ("s04", 2, 12, 5, 9),
    ("s05", 2, 12, 2, 5),
    ("s06", 2, 12, 4, 10),
    ("s07", 2, 12, 5, 7),
    ("s08", 2, 12, 1, 5),
    ("delta", 3, 7, 2, 3),
    ("golf", 2, 2, 1, 2),
    ("foxtrot", 12, 12, 11, 12),
]


@pytest.mark.parametrize("seed,min_d,max_d,expected_n,expected_d", PINNED_TABLE)
def test_pinned_seed_table(seed, min_d, max_d, expected_n, expected_d):
    parts = generate_fraction_parts(seed, min_d, max_d)
    assert (parts.numerator, parts.denominator) == (expected_n, expected_d)
    assert parts.answer_literal == f"{expected_n}/{expected_d}"
    assert isinstance(parts.prompt, str) and parts.prompt


@pytest.mark.parametrize("seed,min_d,max_d,expected_n,expected_d", PINNED_TABLE)
def test_prompt_describes_one_whole_strip_with_equal_sections(
    seed, min_d, max_d, expected_n, expected_d
):
    prompt = generate_fraction_parts(seed, min_d, max_d).prompt
    assert "One whole strip" in prompt
    assert f"split into {expected_d} equal sections" in prompt
    assert f"{expected_n} of those sections are shaded" in prompt
    assert "What fraction of the whole strip is shaded?" in prompt
    assert "exact fraction" in prompt
    assert "equivalent fraction is accepted" in prompt


def test_same_seed_is_deterministic():
    first = generate_fraction_parts("stable-seed", 2, 12)
    second = generate_fraction_parts("stable-seed", 2, 12)
    assert first == second
    assert first.prompt == second.prompt


def test_different_seeds_vary_across_a_set():
    parts = [generate_fraction_parts(f"dist-{i}", 2, 12) for i in range(40)]
    assert len({(p.numerator, p.denominator) for p in parts}) > 1
    # Different seeds reach every strict denominator in the full range.
    assert {p.denominator for p in parts} == set(range(2, 13))


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 3), (5, 9), (11, 12), (12, 12)])
def test_denominator_stays_within_bounds(min_d, max_d):
    for i in range(50):
        parts = generate_fraction_parts(f"bounds-{min_d}-{max_d}-{i}", min_d, max_d)
        assert min_d <= parts.denominator <= max_d


@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 12), (5, 9), (12, 12)])
def test_proper_fraction_invariant(min_d, max_d):
    for i in range(50):
        parts = generate_fraction_parts(f"proper-{min_d}-{max_d}-{i}", min_d, max_d)
        assert 1 <= parts.numerator < parts.denominator
        assert parts.answer_literal == f"{parts.numerator}/{parts.denominator}"


def test_answer_literal_is_unreduced():
    # 4/10 is not reduced to 2/5; the contract says exact unreduced n/d.
    parts = generate_fraction_parts("s06", 2, 12)
    assert (parts.numerator, parts.denominator) == (4, 10)
    assert parts.answer_literal == "4/10"


def test_fraction_parts_is_a_frozen_dataclass():
    parts = generate_fraction_parts("frozen", 2, 12)
    assert is_dataclass(parts)
    assert isinstance(parts, FractionParts)
    with pytest.raises(FrozenInstanceError):
        setattr(parts, "denominator", 12)


@pytest.mark.parametrize(
    "seed,min_d,max_d",
    [
        ("seed", True, 12),
        ("seed", 2, False),
        ("seed", 1, 12),
        ("seed", 2, 13),
        ("seed", 5, 4),
        ("seed", 2.0, 12),
        ("seed", 2, "12"),
        ("", 2, 12),
        ("x" * 129, 2, 12),
    ],
)
def test_invalid_arguments_are_rejected(seed, min_d, max_d):
    with pytest.raises(ValueError):
        generate_fraction_parts(seed, min_d, max_d)


@pytest.mark.parametrize("seed", [None, 7, b"bytes", True])
def test_non_string_seed_is_rejected(seed):
    with pytest.raises(ValueError):
        generate_fraction_parts(seed, 2, 12)


def test_seed_of_exactly_128_characters_is_accepted():
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    parts = generate_fraction_parts(seed, 2, 12)
    assert (parts.numerator, parts.denominator) == (1, 5)


@pytest.mark.parametrize("seed,min_d,max_d,expected_n,expected_d", PINNED_TABLE)
def test_exact_and_equivalent_fractions_grade_correct(
    seed, min_d, max_d, expected_n, expected_d
):
    parts = generate_fraction_parts(seed, min_d, max_d)
    answer = AnswerSpec(kind="fraction", value=parts.answer_literal)
    assert grade_answer_spec(answer, parts.answer_literal).correct is True
    equivalent = f"{parts.numerator * 2}/{parts.denominator * 2}"
    assert grade_answer_spec(answer, equivalent).correct is True


def test_non_equivalent_fraction_does_not_grade_correct():
    parts = generate_fraction_parts("s01", 2, 12)  # 3/4
    answer = AnswerSpec(kind="fraction", value=parts.answer_literal)
    assert grade_answer_spec(answer, "3/5").correct is False
