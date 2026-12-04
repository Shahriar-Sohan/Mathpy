"""FOUND-03D tests: original signed-number order transfer and confirmation scenarios.

Contract under test:
``generate_signed_number_order_scenario(seed, stage=...)`` returns the exact
``SignedNumberOrderQuestion`` from the deterministic generator, drawn from a
stage-tagged digest of the caller's seed, with only ``prompt`` replaced. The
caller's 128-character UTF-8 seed contract is unchanged and the seed is never
truncated. Both scenario modes are original wording behind the inactive
signed-number-order skill: ``transfer`` is a launch-site elevation-reading
comparison relative to the launch level, ``confirmation`` is a counter-change
comparison relative to a starting value. Both prompts print both signed
values with an explicit label and ask for the answer as a signed integer;
neither states the relationship of the two values or the answer.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.signed_number_order import (
    SignedNumberOrderQuestion,
    generate_signed_number_order,
)
from mathmentor.signed_number_order_scenarios import (
    SCENARIO_STAGES,
    _scenario_seed,
    generate_signed_number_order_scenario,
)

STAGES = ("transfer", "confirmation")


def expected_prompt(stage: str, left: int, right: int) -> str:
    """Exact original wording for one scenario mode."""
    if stage == "transfer":
        return (
            "At a launch site, a sensor records two elevation readings relative to the launch level: "
            f"reading A is {left} and reading B is {right}. "
            "Which of the two readings is lower? "
            "Give the lower reading as a signed integer (including zero)."
        )
    return (
        "A counter tracks two changes relative to its starting value: "
        f"change A is {left} and change B is {right}. "
        "Which of the two changes is smaller? "
        "Give the smaller change as a signed integer (including zero)."
    )


def _case_of(question: SignedNumberOrderQuestion) -> str:
    vals = (question.left, question.right)
    if 0 in vals:
        other = vals[0] if vals[1] == 0 else vals[1]
        return "zero_positive" if other > 0 else "zero_negative"
    if vals[0] < 0 and vals[1] < 0:
        return "two_negatives"
    if vals[0] < 0 < vals[1] or vals[1] < 0 < vals[0]:
        return "mixed"
    raise AssertionError(f"unexpected shape: {question!r}")


# --- stage handling ------------------------------------------------------------


def test_stage_tag_separates_the_underlying_draw():
    pairs = [
        (
            generate_signed_number_order_scenario(f"separate-{i}", stage="transfer"),
            generate_signed_number_order_scenario(f"separate-{i}", stage="confirmation"),
        )
        for i in range(40)
    ]
    assert any(
        (transfer.left, transfer.right, transfer.smaller_literal)
        != (confirmation.left, confirmation.right, confirmation.smaller_literal)
        for transfer, confirmation in pairs
    )


def test_scenario_draw_is_domain_separated_from_the_practice_generator():
    assert any(
        (
            generate_signed_number_order_scenario(f"domain-{i}", stage="transfer").left,
            generate_signed_number_order_scenario(f"domain-{i}", stage="transfer").right,
        )
        != (
            generate_signed_number_order(f"domain-{i}").left,
            generate_signed_number_order(f"domain-{i}").right,
        )
        for i in range(40)
    )


@pytest.mark.parametrize("stage", STAGES)
def test_same_seed_and_stage_are_deterministic(stage):
    first = generate_signed_number_order_scenario("stable-seed", stage=stage)
    second = generate_signed_number_order_scenario("stable-seed", stage=stage)
    assert first == second
    assert first.prompt == second.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_only_the_prompt_is_replaced(stage):
    seed = f"replace-{stage}"
    question = generate_signed_number_order_scenario(seed, stage=stage)
    exact = generate_signed_number_order(_scenario_seed(seed, stage))
    assert question == replace(exact, prompt=question.prompt)
    assert question.prompt != exact.prompt


@pytest.mark.parametrize(
    "stage",
    [
        "practice",
        "checkpoint",
        "Transfer",
        "TRANSFER",
        "confirmation ",
        "",
        None,
        1,
        True,
        ["transfer"],
    ],
)
def test_other_stages_are_rejected(stage):
    with pytest.raises(ValueError):
        generate_signed_number_order_scenario("stage-seed", stage=stage)


def test_stage_is_keyword_only():
    with pytest.raises(TypeError):
        generate_signed_number_order_scenario("stage-seed", "transfer")


# --- prompt wording ------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_uses_the_exact_stage_wording_and_labels_both_values(stage):
    for i in range(60):
        question = generate_signed_number_order_scenario(
            f"prompt-{stage}-{i}", stage=stage
        )
        prompt = question.prompt
        assert prompt.strip() == prompt
        assert prompt == expected_prompt(stage, question.left, question.right)
        assert question.smaller_literal == str(min(question.left, question.right))
        # Both signed values are printed with an explicit label, so the two
        # readings can never be confused even when one is the other's suffix.
        if stage == "transfer":
            assert f"reading A is {question.left}" in prompt
            assert f"reading B is {question.right}" in prompt
        else:
            assert f"change A is {question.left}" in prompt
            assert f"change B is {question.right}" in prompt
        # The original practice wording is not kept in either mode.
        assert "Two readings are shown" not in prompt


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_never_states_the_answer_relationship(stage):
    for i in range(40):
        question = generate_signed_number_order_scenario(
            f"relationship-{stage}-{i}", stage=stage
        )
        prompt = question.prompt.lower()
        assert "which of the two" in prompt
        assert "?" in prompt
        # The question asks about the relationship; it never states it.
        assert "lower than" not in prompt
        assert "smaller than" not in prompt
        assert "lower reading is" not in prompt
        assert "smaller change is" not in prompt
        assert "answer" not in prompt
        # No worked value or decomposition leaks through.
        assert "×" not in prompt
        assert "*" not in prompt
        assert " + " not in prompt


def test_transfer_prompt_is_a_launch_site_elevation_comparison():
    for i in range(40):
        question = generate_signed_number_order_scenario(
            f"transfer-copy-{i}", stage="transfer"
        )
        lowered = question.prompt.lower()
        assert "launch site" in lowered
        assert "launch level" in lowered
        assert "elevation reading" in lowered
        assert "counter" not in lowered
        assert "starting value" not in lowered


def test_confirmation_prompt_is_a_counter_change_comparison():
    for i in range(40):
        question = generate_signed_number_order_scenario(
            f"confirmation-copy-{i}", stage="confirmation"
        )
        lowered = question.prompt.lower()
        assert "counter" in lowered
        assert "starting value" in lowered
        assert "change" in lowered
        assert "launch" not in lowered
        assert "elevation" not in lowered


def test_both_modes_use_distinct_wording():
    transfer = generate_signed_number_order_scenario(
        "same-seed", stage="transfer"
    )
    confirmation = generate_signed_number_order_scenario(
        "same-seed", stage="confirmation"
    )
    assert transfer.prompt != confirmation.prompt


# --- exact questions and cases --------------------------------------------------


def test_scenario_returns_a_frozen_signed_number_order_question():
    question = generate_signed_number_order_scenario(
        "frozen-scenario", stage="transfer"
    )
    assert is_dataclass(question)
    assert isinstance(question, SignedNumberOrderQuestion)
    assert [field.name for field in fields(question)] == [
        "left",
        "right",
        "smaller_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "prompt", "changed")


@pytest.mark.parametrize("stage", STAGES)
def test_case_shapes_are_preserved(stage):
    shapes = set()
    for i in range(100):
        question = generate_signed_number_order_scenario(
            f"shapes-{stage}-{i}", stage=stage
        )
        assert question.left != question.right
        assert -20 <= question.left <= 20
        assert -20 <= question.right <= 20
        assert question.smaller_literal == str(min(question.left, question.right))
        shapes.add(_case_of(question))
    assert shapes == {"two_negatives", "mixed", "zero_positive", "zero_negative"}


@pytest.mark.parametrize("stage", STAGES)
def test_pinned_regression_values(stage):
    question = generate_signed_number_order_scenario(
        f"pin-{stage}-0", stage=stage
    )
    if stage == "transfer":
        assert (question.left, question.right, question.smaller_literal) == (0, 14, "0")
    else:
        assert (question.left, question.right, question.smaller_literal) == (0, -16, "-16")
    assert question.prompt == expected_prompt(stage, question.left, question.right)


# --- seed validation ------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", [None, 7, b"bytes", True, ["seed"], "", "x" * 129])
def test_invalid_seeds_are_rejected(stage, seed):
    with pytest.raises(ValueError):
        generate_signed_number_order_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(stage, seed):
    with pytest.raises(ValueError):
        generate_signed_number_order_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
def test_seed_of_exactly_128_characters_is_accepted_and_not_truncated(stage):
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_signed_number_order_scenario(seed, stage=stage)
    second = generate_signed_number_order_scenario(seed, stage=stage)
    assert first == second

    # Two seeds that differ only in the final character must not collapse
    # to the same draw: the digest consumes the whole seed.
    last_a = seed[:-1] + "a"
    last_b = seed[:-1] + "b"
    assert len(last_a) == len(last_b) == 128
    question_a = generate_signed_number_order_scenario(last_a, stage=stage)
    question_b = generate_signed_number_order_scenario(last_b, stage=stage)
    assert (question_a.left, question_a.right, question_a.smaller_literal) != (
        question_b.left,
        question_b.right,
        question_b.smaller_literal,
    )


@pytest.mark.parametrize("stage", STAGES)
def test_non_ascii_128_character_seed_is_accepted(stage):
    seed = "π" * 127 + "é"
    assert len(seed) == 128
    first = generate_signed_number_order_scenario(seed, stage=stage)
    second = generate_signed_number_order_scenario(seed, stage=stage)
    assert first == second


# --- exact grade -----------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_exact_public_integer_grader_accepts_scenario_answers(stage):
    for i in range(20):
        question = generate_signed_number_order_scenario(
            f"grade-{stage}-{i}", stage=stage
        )
        expected = int(question.smaller_literal)
        answer = AnswerSpec(kind="integer", value=question.smaller_literal)
        result = grade_answer_spec(answer, question.smaller_literal)
        assert result.correct is True
        assert result.parsed == expected
        assert grade_answer_spec(answer, str(expected + 1)).correct is False
        assert grade_answer_spec(answer, str(expected - 1)).correct is False
