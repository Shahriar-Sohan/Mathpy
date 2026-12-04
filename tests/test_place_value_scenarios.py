"""FOUND-02D tests: original place-value transfer and confirmation scenarios.

Contract under test:
``generate_place_value_scenario(seed, min_digits, max_digits, *, stage)``
returns a ``PlaceValueQuestion`` whose number, place, digit and
``answer_literal`` come from the exact deterministic generator, with only the
prompt replaced. The generator seed is derived through a stage-tagged digest
of the caller's seed, so the 128-character seed bound still applies to the
caller's UTF-8 string and no part of it is truncated.

Both scenario modes are original wording behind the inactive place-value
skill: ``transfer`` is a robot-parts inventory log, ``confirmation`` is a
decimal counter display. A prompt names only the modelled number and place —
never the answer literal or a decomposition — and makes no exam/source claim.
"""
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
import re

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.place_value import (
    PLACE_NAMES,
    PlaceValueQuestion,
    _scenario_seed,
    generate_place_value,
    generate_place_value_scenario,
)

STAGES = ("transfer", "confirmation")

PLACE_MULTIPLIERS = {
    "ones": 1,
    "tens": 10,
    "hundreds": 100,
    "thousands": 1000,
}


def digit_at(number: int, place: str) -> int:
    return (number // PLACE_MULTIPLIERS[place]) % 10


def expected_prompt(stage: str, number: int, place: str) -> str:
    """Exact original wording for one scenario mode."""
    if stage == "transfer":
        return (
            f"A robot parts inventory log totals {number} parts. "
            f"A technician needs the value contributed by the digit in the {place} place. "
            "What value does that digit contribute to the total? "
            "Give the exact value as a whole number."
        )
    return (
        f"A decimal counter display shows {number}. "
        f"A checker needs the value of the digit in the {place} position. "
        "What value does that digit contribute? "
        "Give the exact value as a whole number."
    )


def assert_standalone_absent(token: str, text: str) -> None:
    """Assert ``token`` does not appear as a standalone whole number."""
    assert re.search(rf"(?<!\w){re.escape(token)}(?!\w)", text) is None, (
        f"prompt leaks the answer token {token!r}: {text!r}"
    )


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    "min_d,max_d", [(2, 2), (2, 3), (2, 4), (3, 4), (4, 4)]
)
def test_scenario_fields_are_consistent_with_the_modelled_number(
    stage, min_d, max_d
):
    for i in range(25):
        question = generate_place_value_scenario(
            f"fields-{stage}-{min_d}-{max_d}-{i}",
            min_d,
            max_d,
            stage=stage,
        )
        text = str(question.number)
        assert type(question.number) is int
        assert min_d <= len(text) <= max_d
        assert text[0] != "0"
        assert question.place in PLACE_NAMES[: len(text)]
        assert type(question.digit) is int
        assert question.digit == digit_at(question.number, question.place)
        expected = question.digit * PLACE_MULTIPLIERS[question.place]
        assert question.answer_literal == str(expected)
        assert type(question.answer_literal) is str


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_uses_the_exact_stage_wording_and_model_only(stage):
    for i in range(60):
        question = generate_place_value_scenario(
            f"prompt-{stage}-{i}", 2, 4, stage=stage
        )
        prompt = question.prompt
        assert prompt.strip() == prompt
        assert prompt == expected_prompt(stage, question.number, question.place)
        assert prompt.count(str(question.number)) == 1
        # Only the modelled number and place are present: no worked value,
        # answer literal, decomposition or expression.
        if question.answer_literal != str(question.number):
            assert_standalone_absent(question.answer_literal, prompt)
        assert f"{question.digit} {question.place}" not in prompt
        assert "×" not in prompt
        assert "*" not in prompt
        assert " + " not in prompt


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_is_not_the_original_practice_wording(stage):
    for i in range(40):
        question = generate_place_value_scenario(
            f"wording-{stage}-{i}", 2, 4, stage=stage
        )
        assert f"In the number {question.number}" not in question.prompt
        assert (
            f"what value does the digit in the {question.place} place contribute?"
            not in question.prompt
        )


def test_transfer_prompt_is_a_robot_parts_inventory_log():
    for i in range(40):
        question = generate_place_value_scenario(
            f"transfer-copy-{i}", 2, 4, stage="transfer"
        )
        lowered = question.prompt.lower()
        assert "robot parts" in lowered
        assert "inventory log" in lowered
        assert "total" in lowered
        assert "decimal" not in lowered
        assert "position" not in lowered


def test_confirmation_prompt_is_a_decimal_counter_display():
    for i in range(40):
        question = generate_place_value_scenario(
            f"confirmation-copy-{i}", 2, 4, stage="confirmation"
        )
        lowered = question.prompt.lower()
        assert "decimal counter display" in lowered
        assert "position" in lowered
        assert "robot" not in lowered
        assert "inventory" not in lowered


def test_both_modes_have_distinct_original_wording():
    transfer = generate_place_value_scenario(
        "same-scenario-seed", 2, 4, stage="transfer"
    )
    confirmation = generate_place_value_scenario(
        "same-scenario-seed", 2, 4, stage="confirmation"
    )
    assert transfer.prompt != confirmation.prompt
    assert "robot parts" in transfer.prompt.lower()
    assert "decimal counter display" in confirmation.prompt.lower()


@pytest.mark.parametrize("stage", STAGES)
def test_same_seed_and_stage_are_deterministic(stage):
    first = generate_place_value_scenario(
        "stable-scenario-seed", 2, 4, stage=stage
    )
    second = generate_place_value_scenario(
        "stable-scenario-seed", 2, 4, stage=stage
    )
    assert first == second
    assert first.prompt == second.prompt


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("min_d,max_d", [(2, 2), (2, 4), (4, 4)])
def test_only_the_prompt_is_replaced(stage, min_d, max_d):
    seed = f"replace-{stage}-{min_d}-{max_d}"
    question = generate_place_value_scenario(seed, min_d, max_d, stage=stage)
    exact = generate_place_value(_scenario_seed(seed, stage), min_d, max_d)
    assert question == replace(exact, prompt=question.prompt)
    assert question.prompt != exact.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_seed_variation_changes_the_modelled_question(stage):
    questions = [
        generate_place_value_scenario(
            f"variation-{stage}-{i}", 2, 4, stage=stage
        )
        for i in range(80)
    ]
    assert len({question.number for question in questions}) > 1
    assert len({(question.number, question.place) for question in questions}) > 1
    assert {question.place for question in questions} == set(PLACE_NAMES)


def test_stage_tag_separates_the_underlying_question_draw():
    pairs = [
        (
            generate_place_value_scenario(
                f"separate-{i}", 2, 4, stage="transfer"
            ),
            generate_place_value_scenario(
                f"separate-{i}", 2, 4, stage="confirmation"
            ),
        )
        for i in range(40)
    ]
    assert any(
        (transfer.number, transfer.place)
        != (confirmation.number, confirmation.place)
        for transfer, confirmation in pairs
    )


def test_scenario_draw_is_domain_separated_from_the_practice_generator():
    assert any(
        (
            generate_place_value_scenario(
                f"domain-{i}", 2, 4, stage="transfer"
            ).number,
            generate_place_value_scenario(
                f"domain-{i}", 2, 4, stage="transfer"
            ).place,
        )
        != (
            generate_place_value(f"domain-{i}", 2, 4).number,
            generate_place_value(f"domain-{i}", 2, 4).place,
        )
        for i in range(40)
    )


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
        generate_place_value_scenario("stage-seed", 2, 4, stage=stage)


def test_stage_is_keyword_only():
    with pytest.raises(TypeError):
        generate_place_value_scenario("stage-seed", 2, 4, "transfer")


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    "min_d,max_d",
    [
        (True, 4),
        (2, False),
        (1, 4),
        (2, 5),
        (3, 2),
        (2.0, 4),
        (2, "4"),
        (-1, 4),
    ],
)
def test_invalid_bounds_are_rejected(stage, min_d, max_d):
    with pytest.raises(ValueError):
        generate_place_value_scenario("seed", min_d, max_d, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    "seed", [None, 7, b"bytes", True, ["seed"], "", "x" * 129]
)
def test_invalid_seeds_are_rejected(stage, seed):
    with pytest.raises(ValueError):
        generate_place_value_scenario(seed, 2, 4, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(stage, seed):
    with pytest.raises(ValueError):
        generate_place_value_scenario(seed, 2, 4, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
def test_seed_of_exactly_128_characters_is_accepted_and_not_truncated(stage):
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_place_value_scenario(seed, 2, 4, stage=stage)
    second = generate_place_value_scenario(seed, 2, 4, stage=stage)
    assert first == second
    assert 2 <= len(str(first.number)) <= 4

    # Two seeds that differ only in the final character must not collapse to
    # the same draw: the digest consumes the whole seed rather than cutting it
    # to a shorter prefix.
    last_a = seed[:-1] + "a"
    last_b = seed[:-1] + "b"
    assert len(last_a) == len(last_b) == 128
    question_a = generate_place_value_scenario(last_a, 2, 4, stage=stage)
    question_b = generate_place_value_scenario(last_b, 2, 4, stage=stage)
    assert (question_a.number, question_a.place) != (
        question_b.number,
        question_b.place,
    )


@pytest.mark.parametrize("stage", STAGES)
def test_non_ascii_128_character_seed_is_accepted(stage):
    seed = "π" * 127 + "é"
    assert len(seed) == 128
    first = generate_place_value_scenario(seed, 2, 4, stage=stage)
    second = generate_place_value_scenario(seed, 2, 4, stage=stage)
    assert first == second
    assert 2 <= len(str(first.number)) <= 4


def test_scenario_returns_a_frozen_place_value_question():
    question = generate_place_value_scenario(
        "frozen-scenario", 2, 4, stage="transfer"
    )
    assert is_dataclass(question)
    assert isinstance(question, PlaceValueQuestion)
    assert [field.name for field in fields(question)] == [
        "number",
        "place",
        "digit",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "prompt", "changed")


@pytest.mark.parametrize("stage", STAGES)
def test_exact_public_integer_grader_accepts_scenario_answers(stage):
    for i in range(20):
        question = generate_place_value_scenario(
            f"grade-{stage}-{i}", 2, 4, stage=stage
        )
        expected = question.digit * PLACE_MULTIPLIERS[question.place]
        answer = AnswerSpec(kind="integer", value=question.answer_literal)
        result = grade_answer_spec(answer, question.answer_literal)
        assert result.correct is True
        assert result.parsed == expected
        assert grade_answer_spec(answer, str(expected + 10)).correct is False
