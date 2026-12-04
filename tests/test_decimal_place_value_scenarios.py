"""FOUND-04D tests: original decimal-place-value transfer and confirmation scenarios.

Contract under test:
``generate_decimal_place_value_scenario(seed, stage=...)`` returns the exact
``DecimalPlaceValueQuestion`` from the deterministic generator, drawn from a
stage-tagged digest of the caller's seed, with only ``prompt`` replaced. The
caller's 128-character UTF-8 seed contract is unchanged and the seed is never
truncated. Both scenario modes are original wording behind the inactive
decimal-place-value skill: ``transfer`` is a battery-gauge reading of a
fraction of one full charge, ``confirmation`` is a robot motion measured as a
fraction of one unit — both ask for the exact decimal amount as a fraction of
that one unit. Neither prompt states the decimal answer, converts to a
percentage, or requests a unit symbol. No collision-impossibility claim is made.

Tests are compact: DTO equality, prompt differences, invalid stage/seed and
determinism, both scales and the exact rational grader.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.decimal_place_value import (
    DecimalPlaceValueQuestion,
    generate_decimal_place_value,
)
from mathmentor.decimal_place_value_scenarios import (
    SCENARIO_STAGES,
    _scenario_seed,
    generate_decimal_place_value_scenario,
)

STAGES = ("transfer", "confirmation")


def expected_prompt(stage: str, numerator: int, denominator: int) -> str:
    """Exact original wording for one scenario mode."""
    if stage == "transfer":
        return (
            "A battery gauge reports "
            f"{numerator}/{denominator} of one full charge. "
            "What is that amount as a decimal fraction of the one full charge? "
            "Give the exact decimal. An equivalent exact fraction is also accepted, "
            "because the grader compares exact rational values."
        )
    return (
        "A robot motion is measured as "
        f"{numerator}/{denominator} of one unit. "
        "What is that measured motion as a decimal fraction of the one unit? "
        "Give the exact decimal. An equivalent exact fraction is also accepted, "
        "because the grader compares exact rational values."
    )


def find_question(predicate, *, label, stage, limit=2000):
    """Return the first generated question matching ``predicate``."""
    for i in range(limit):
        question = generate_decimal_place_value_scenario(
            f"{label}-{i}", stage=stage
        )
        if predicate(question):
            return question
    raise AssertionError(f"no {label} question found in {limit} deterministic seeds")


# --- stage handling -----------------------------------------------------------


def test_stage_tag_separates_the_underlying_draw():
    pairs = [
        (
            generate_decimal_place_value_scenario(f"separate-{i}", stage="transfer"),
            generate_decimal_place_value_scenario(f"separate-{i}", stage="confirmation"),
        )
        for i in range(40)
    ]
    assert any(
        (transfer.numerator, transfer.denominator, transfer.decimal_text)
        != (confirmation.numerator, confirmation.denominator, confirmation.decimal_text)
        for transfer, confirmation in pairs
    )


def test_scenario_draw_is_domain_separated_from_the_practice_generator():
    assert any(
        (
            generate_decimal_place_value_scenario(f"domain-{i}", stage="transfer").numerator,
            generate_decimal_place_value_scenario(f"domain-{i}", stage="transfer").denominator,
        )
        != (
            generate_decimal_place_value(f"domain-{i}").numerator,
            generate_decimal_place_value(f"domain-{i}").denominator,
        )
        for i in range(40)
    )


@pytest.mark.parametrize("stage", STAGES)
def test_same_seed_and_stage_are_deterministic(stage):
    first = generate_decimal_place_value_scenario("stable-seed", stage=stage)
    second = generate_decimal_place_value_scenario("stable-seed", stage=stage)
    assert first == second
    assert first.prompt == second.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_only_the_prompt_is_replaced(stage):
    seed = f"replace-{stage}"
    question = generate_decimal_place_value_scenario(seed, stage=stage)
    exact = generate_decimal_place_value(_scenario_seed(seed, stage))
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
        generate_decimal_place_value_scenario("stage-seed", stage=stage)


def test_stage_is_keyword_only():
    with pytest.raises(TypeError):
        generate_decimal_place_value_scenario("stage-seed", "transfer")


# --- DTO equality --------------------------------------------------------------


def test_scenario_returns_a_frozen_decimal_place_value_question():
    question = generate_decimal_place_value_scenario(
        "frozen-scenario", stage="transfer"
    )
    assert is_dataclass(question)
    assert isinstance(question, DecimalPlaceValueQuestion)
    assert [field.name for field in fields(question)] == [
        "numerator",
        "denominator",
        "decimal_text",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "prompt", "changed")


# --- prompt wording -----------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_uses_the_exact_stage_wording(stage):
    for i in range(60):
        question = generate_decimal_place_value_scenario(
            f"prompt-{stage}-{i}", stage=stage
        )
        prompt = question.prompt
        assert prompt.strip() == prompt
        assert prompt == expected_prompt(stage, question.numerator, question.denominator)
        assert f"{question.numerator}/{question.denominator}" in prompt
        assert "decimal" in prompt
        assert "equivalent exact fraction" in prompt
        # No percentage conversion, no unit symbol requested.
        assert "%" not in prompt
        assert "percentage" not in prompt.lower()
        # The practice wording is not kept in either mode.
        assert "Convert the fraction" not in prompt


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_never_reveals_the_exact_answer(stage):
    for i in range(40):
        question = generate_decimal_place_value_scenario(
            f"reveal-{stage}-{i}", stage=stage
        )
        assert question.decimal_text not in question.prompt
        assert question.answer_literal not in question.prompt


def test_transfer_prompt_is_a_battery_gauge_reading():
    for i in range(40):
        question = generate_decimal_place_value_scenario(
            f"transfer-copy-{i}", stage="transfer"
        )
        lowered = question.prompt.lower()
        assert "battery gauge" in lowered
        assert "full charge" in lowered
        assert "robot" not in lowered
        assert "measured as" not in lowered


def test_confirmation_prompt_is_a_robot_motion_measure():
    for i in range(40):
        question = generate_decimal_place_value_scenario(
            f"confirmation-copy-{i}", stage="confirmation"
        )
        lowered = question.prompt.lower()
        assert "robot motion" in lowered
        assert "measured" in lowered
        assert "unit" in lowered
        assert "battery" not in lowered
        assert "charge" not in lowered


def test_both_modes_use_distinct_wording():
    transfer = generate_decimal_place_value_scenario(
        "same-seed", stage="transfer"
    )
    confirmation = generate_decimal_place_value_scenario(
        "same-seed", stage="confirmation"
    )
    assert transfer.prompt != confirmation.prompt


# --- both scales and the exact rational grader --------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_both_scales_are_reached(stage):
    denominators = {
        generate_decimal_place_value_scenario(f"scales-{stage}-{i}", stage=stage).denominator
        for i in range(60)
    }
    assert denominators == {10, 100}


@pytest.mark.parametrize("stage", STAGES)
def test_tenths_scale_is_one_place(stage):
    question = find_question(
        lambda q: q.denominator == 10, label="tenths-scale", stage=stage
    )
    assert question.decimal_text == f"0.{question.numerator}"
    assert len(question.decimal_text) == 3
    assert question.answer_literal == question.decimal_text


@pytest.mark.parametrize("stage", STAGES)
def test_hundredths_scale_is_two_places(stage):
    question = find_question(
        lambda q: q.denominator == 100, label="hundredths-scale", stage=stage
    )
    assert question.decimal_text == f"0.{question.numerator:02d}"
    assert len(question.decimal_text) == 4
    assert question.answer_literal == question.decimal_text


@pytest.mark.parametrize("stage", STAGES)
def test_exact_rational_grader_accepts_scenario_answers(stage):
    for i in range(20):
        question = generate_decimal_place_value_scenario(
            f"grade-{stage}-{i}", stage=stage
        )
        answer = AnswerSpec(kind="fraction", value=question.answer_literal)
        # the exact decimal answer
        assert grade_answer_spec(answer, question.answer_literal).correct is True
        # the given fraction is accepted, exactly as the prompt instructs
        assert (
            grade_answer_spec(
                answer,
                f"{question.numerator}/{question.denominator}",
            ).correct
            is True
        )
        # a non-reduced equivalent of the same value is also accepted
        assert (
            grade_answer_spec(
                answer,
                f"{question.numerator * 2}/{question.denominator * 2}",
            ).correct
            is True
        )


@pytest.mark.parametrize("stage", STAGES)
def test_exact_rational_grader_rejects_wrong_answers(stage):
    for i in range(20):
        question = generate_decimal_place_value_scenario(
            f"wrong-{stage}-{i}", stage=stage
        )
        answer = AnswerSpec(kind="fraction", value=question.answer_literal)
        last = ord(question.decimal_text[-1]) - ord("0")
        wrong_raw = question.decimal_text[:-1] + str((last + 1) % 10)
        assert wrong_raw != question.decimal_text
        assert grade_answer_spec(answer, wrong_raw).correct is False


# --- pinned regression values ---------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_pinned_regression_values(stage):
    question = generate_decimal_place_value_scenario(
        f"pin-{stage}-0", stage=stage
    )
    assert question.numerator == 1
    assert question.denominator == 100
    assert question.decimal_text == "0.01"
    assert question.answer_literal == "0.01"
    assert question.prompt == expected_prompt(stage, 1, 100)

    question_tenths = generate_decimal_place_value_scenario(
        f"pin-{stage}-1", stage=stage
    )
    if stage == "transfer":
        assert question_tenths.numerator == 3
        assert question_tenths.decimal_text == "0.3"
    else:
        assert question_tenths.numerator == 7
        assert question_tenths.decimal_text == "0.7"
    assert question_tenths.denominator == 10
    assert question_tenths.prompt == expected_prompt(
        stage, question_tenths.numerator, question_tenths.denominator
    )


# --- seed validation -----------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", [None, 7, b"bytes", True, ["seed"], "", "x" * 129])
def test_invalid_seeds_are_rejected(stage, seed):
    with pytest.raises(ValueError):
        generate_decimal_place_value_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(stage, seed):
    with pytest.raises(ValueError):
        generate_decimal_place_value_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
def test_seed_of_exactly_128_characters_is_accepted_and_not_truncated(stage):
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_decimal_place_value_scenario(seed, stage=stage)
    second = generate_decimal_place_value_scenario(seed, stage=stage)
    assert first == second

    # Two seeds that differ only in the final character must not collapse
    # to the same draw: the digest consumes the whole seed.
    last_a = seed[:-1] + "a"
    last_b = seed[:-1] + "b"
    assert len(last_a) == len(last_b) == 128
    question_a = generate_decimal_place_value_scenario(last_a, stage=stage)
    question_b = generate_decimal_place_value_scenario(last_b, stage=stage)
    assert (question_a.numerator, question_a.denominator, question_a.decimal_text) != (
        question_b.numerator,
        question_b.denominator,
        question_b.decimal_text,
    )


@pytest.mark.parametrize("stage", STAGES)
def test_non_ascii_128_character_seed_is_accepted(stage):
    seed = "π" * 127 + "é"
    assert len(seed) == 128
    first = generate_decimal_place_value_scenario(seed, stage=stage)
    second = generate_decimal_place_value_scenario(seed, stage=stage)
    assert first == second
