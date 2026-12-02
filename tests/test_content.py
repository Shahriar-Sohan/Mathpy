"""TDD tests for seeded variant generation (beginner counting/equal groups)."""
import pytest

from mathmentor.contracts import ExerciseSpec
from mathmentor.content import generate_variants


def _count_spec():
    return ExerciseSpec(
        family="count_items", context="counters", min_value=2, max_value=20,
        min_groups=None, max_groups=None,
    )


def _equal_groups_spec():
    return ExerciseSpec(
        family="equal_groups", context="counters", min_value=2, max_value=9,
        min_groups=2, max_groups=5,
    )


def test_count_items_deterministic_for_same_seed():
    a = generate_variants(_count_spec(), seeds=[1, 2, 3])
    b = generate_variants(_count_spec(), seeds=[1, 2, 3])
    assert a == b


def test_count_items_value_within_bounds():
    variants = generate_variants(_count_spec(), seeds=list(range(1, 200)))
    values = [v.answer.value for v in variants]
    for v in variants:
        val = int(v.answer.value)
        assert 2 <= val <= 20


def test_count_items_distinct_seeds_give_distinct_questions():
    variants = generate_variants(_count_spec(), seeds=[1, 2, 3, 4, 5])
    answers = {v.answer.value for v in variants}
    assert len(answers) >= 2  # not all identical


def test_equal_groups_answer_is_per_group_and_product_consistent():
    variants = generate_variants(_equal_groups_spec(), seeds=[101, 202])
    for v in variants:
        total = _parse_equal_groups_prompt(v.prompt)
        per_group = int(v.answer.value)
        assert total == per_group * _parse_groups(v.prompt)


def test_equal_groups_value_within_bounds():
    variants = generate_variants(_equal_groups_spec(), seeds=list(range(1, 100)))
    for v in variants:
        val = int(v.answer.value)
        assert 2 <= val <= 9


def test_equal_groups_prompt_names_total_and_groups():
    variants = generate_variants(_equal_groups_spec(), seeds=[7])
    prompt = variants[0].prompt
    assert "counters" in prompt
    assert "group" in prompt.lower() or "equal" in prompt.lower()


def test_prompt_actually_lists_items():
    # count_items prompt should visually list items so a learner can count.
    variants = generate_variants(_count_spec(), seeds=[1])
    prompt = variants[0].prompt
    assert "●" in prompt


def test_unknown_family_rejected():
    import pytest
    from mathmentor.errors import GraphValidationError
    spec = ExerciseSpec(
        family="nope", context="counters", min_value=2, max_value=20,
        min_groups=None, max_groups=None,
    )
    with pytest.raises(GraphValidationError):
        generate_variants(spec, seeds=[1])


def test_invalid_bounds_rejected():
    import pytest
    from mathmentor.errors import GraphValidationError
    spec = ExerciseSpec(
        family="count_items", context="counters", min_value=10, max_value=2,
        min_groups=None, max_groups=None,
    )
    with pytest.raises(GraphValidationError):
        generate_variants(spec, seeds=[1])


def test_question_carries_stable_id_and_kind():
    variants = generate_variants(_count_spec(), seeds=[42])
    q = variants[0]
    assert q.kind == "count_items"
    assert q.id.startswith("q.count_items.42")


def test_answer_uses_constrained_integer_grammar():
    variants = generate_variants(_count_spec(), seeds=[1, 2, 3])
    for v in variants:
        # strict integer grammar, no symbols beyond digits
        import re
        assert re.fullmatch(r"-?[0-9]+", v.answer.value)


def _parse_equal_groups_prompt(prompt):
    # prompt contains: "N counters" and "G groups"
    import re
    m = re.search(r"(\d+)\s+counters", prompt)
    assert m is not None
    return int(m.group(1))


def _parse_groups(prompt):
    import re
    m = re.search(r"(\d+)\s+equal groups", prompt)
    assert m is not None
    return int(m.group(1))
