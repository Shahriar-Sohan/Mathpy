"""CBSE12-MAT-01F tests: original matrix-entry transfer and confirmation scenarios.

Contract under test: ``generate_matrix_entry_scenario(seed, stage=...)``
returns the exact ``MatrixEntryQuestion`` from the deterministic generator,
drawn from a stage-tagged digest of the caller's seed, with only ``prompt``
replaced. The caller's 128-character UTF-8 seed contract is unchanged and
the whole seed is consumed. ``transfer`` is a robot height-map grid of signed
height offsets relative to zero; ``confirmation`` is an image filter's grid
of signed brightness adjustments. Both prompts print every row label and
every exact integer, state the one-based row-then-column convention, and ask
for the entry without repeating or otherwise singling out the answer outside
the printed matrix. No collision-impossibility claim is made.
"""
import re
from dataclasses import replace

import pytest

from mathmentor.contracts import AnswerSpec
from mathmentor.grading import grade_answer_spec
from mathmentor.matrix_entry import MatrixEntryQuestion, generate_matrix_entry
from mathmentor.matrix_entry_scenarios import (
    SCENARIO_STAGES,
    _scenario_seed,
    generate_matrix_entry_scenario,
)

STAGES = ("transfer", "confirmation")


def _shape(question: MatrixEntryQuestion) -> tuple[int, int]:
    return len(question.entries), len(question.entries[0])


def _rendered_rows(question: MatrixEntryQuestion) -> str:
    return " ".join(
        f"Row {index}: [{', '.join(str(value) for value in values)}]."
        for index, values in enumerate(question.entries, start=1)
    )


def expected_prompt(
    stage: str, entries: tuple[tuple[int, ...], ...], row: int, column: int
) -> str:
    """Exact original scenario wording for one stage."""
    rows = len(entries)
    columns = len(entries[0])
    row_labels = " ".join(
        f"Row {index}: [{', '.join(str(value) for value in values)}]."
        for index, values in enumerate(entries, start=1)
    )
    if stage == "transfer":
        lead = (
            "A robot's height-map grid records signed height offsets "
            f"relative to zero. The grid has {rows} rows and {columns} columns. "
        )
        ask = f"What height offset is recorded in row {row}, column {column}? "
    else:
        lead = (
            "An image filter applies a grid of signed brightness adjustments "
            f"to a picture. The grid has {rows} rows and {columns} columns. "
        )
        ask = f"What adjustment is applied in row {row}, column {column}? "
    return (
        f"{lead}{row_labels} "
        "Rows are numbered from 1 starting at the top, and columns are "
        "numbered from 1 starting at the left. "
        f"{ask}Give the exact integer."
    )


def _find_question(predicate, *, stage: str, limit: int = 500) -> MatrixEntryQuestion:
    for i in range(limit):
        question = generate_matrix_entry_scenario(f"find-{stage}-{i}", stage=stage)
        if predicate(question):
            return question
    raise AssertionError(f"no matching question in {limit} deterministic seeds")


# --- stage handling and deterministic reuse -----------------------------------


def test_stage_tag_separates_the_underlying_draw():
    pairs = [
        (
            generate_matrix_entry_scenario(f"separate-{i}", stage="transfer"),
            generate_matrix_entry_scenario(f"separate-{i}", stage="confirmation"),
        )
        for i in range(40)
    ]
    assert any(
        (transfer.entries, transfer.row, transfer.column, transfer.answer_literal)
        != (
            confirmation.entries,
            confirmation.row,
            confirmation.column,
            confirmation.answer_literal,
        )
        for transfer, confirmation in pairs
    )


def test_scenario_draw_is_domain_separated_from_the_practice_generator():
    assert any(
        (
            generate_matrix_entry_scenario(f"domain-{i}", stage="transfer").entries,
            generate_matrix_entry_scenario(f"domain-{i}", stage="transfer").row,
            generate_matrix_entry_scenario(f"domain-{i}", stage="transfer").column,
        )
        != (
            generate_matrix_entry(f"domain-{i}").entries,
            generate_matrix_entry(f"domain-{i}").row,
            generate_matrix_entry(f"domain-{i}").column,
        )
        for i in range(40)
    )


@pytest.mark.parametrize("stage", STAGES)
def test_same_seed_and_stage_are_deterministic(stage):
    first = generate_matrix_entry_scenario("stable-seed", stage=stage)
    second = generate_matrix_entry_scenario("stable-seed", stage=stage)
    assert first == second
    assert first.prompt == second.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_only_the_prompt_is_replaced(stage):
    seed = f"replace-{stage}"
    question = generate_matrix_entry_scenario(seed, stage=stage)
    exact = generate_matrix_entry(_scenario_seed(seed, stage))
    assert isinstance(question, MatrixEntryQuestion)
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
        generate_matrix_entry_scenario("stage-seed", stage=stage)


def test_stage_is_keyword_only():
    with pytest.raises(TypeError):
        generate_matrix_entry_scenario("stage-seed", "transfer")


# --- prompt wording ------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_uses_the_exact_stage_wording_and_includes_every_value(stage):
    for i in range(40):
        question = generate_matrix_entry_scenario(f"prompt-{stage}-{i}", stage=stage)
        prompt = question.prompt
        rows, columns = _shape(question)
        assert prompt.strip() == prompt
        assert prompt == expected_prompt(
            stage, question.entries, question.row, question.column
        )
        assert f"The grid has {rows} rows and {columns} columns." in prompt
        assert _rendered_rows(question) in prompt
        assert (
            "Rows are numbered from 1 starting at the top, and columns are "
            "numbered from 1 starting at the left." in prompt
        )
        assert f"row {question.row}, column {question.column}?" in prompt
        assert prompt.endswith("Give the exact integer.")
        # Plain text only: no KaTeX/LaTeX delimiters or markup assumptions.
        assert "$" not in prompt
        assert "\\" not in prompt
        # The canonical practice prompt is not reused.
        practice = generate_matrix_entry(_scenario_seed(f"prompt-{stage}-{i}", stage))
        assert prompt != practice.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_does_not_single_out_the_answer_outside_the_matrix(stage):
    for i in range(40):
        question = generate_matrix_entry_scenario(f"reveal-{stage}-{i}", stage=stage)
        prompt = question.prompt
        rows = _rendered_rows(question)
        lowered = prompt.lower()
        values = [str(value) for values in question.entries for value in values]
        # Every exact cell value is printed exactly once, in its row.
        cell_text = re.sub(r"Row \d+:", "", rows)
        assert re.findall(r"(?<![\w.])-?\d+(?![\w.])", cell_text) == values
        assert question.answer_literal in values
        assert prompt.count(rows) == 1
        # No separate answer sentence or worked value is added.
        assert "answer is" not in lowered
        assert "the entry is" not in lowered
        assert "the value is" not in lowered
        assert "=" not in prompt


def test_transfer_prompt_is_a_robot_height_map():
    question = generate_matrix_entry_scenario("transfer-copy", stage="transfer")
    lowered = question.prompt.lower()
    assert "robot" in lowered
    assert "height-map grid" in lowered
    assert "signed height offsets" in lowered
    assert "relative to zero" in lowered
    assert "image filter" not in lowered
    assert "brightness adjustment" not in lowered


def test_confirmation_prompt_is_an_image_filter_grid():
    question = generate_matrix_entry_scenario("confirmation-copy", stage="confirmation")
    lowered = question.prompt.lower()
    assert "image filter" in lowered
    assert "signed brightness adjustments" in lowered
    assert "robot" not in lowered
    assert "height" not in lowered


def test_both_modes_use_distinct_wording():
    transfer = generate_matrix_entry_scenario("same-seed", stage="transfer")
    confirmation = generate_matrix_entry_scenario("same-seed", stage="confirmation")
    assert transfer.prompt != confirmation.prompt


# --- exact question, position and grader --------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_positions_are_one_based_and_never_row_column_swapped(stage):
    for i in range(200):
        question = generate_matrix_entry_scenario(f"position-{stage}-{i}", stage=stage)
        assert 1 <= question.row <= len(question.entries)
        assert 1 <= question.column <= len(question.entries[0])
        assert question.answer_literal == str(
            question.entries[question.row - 1][question.column - 1]
        )

    # A rectangular, non-diagonal case where the transposed lookup is also in
    # bounds but holds a different value proves the indices are not swapped.
    def transposed_is_valid_and_different(candidate: MatrixEntryQuestion) -> bool:
        rows, columns = _shape(candidate)
        if rows == columns or candidate.row == candidate.column:
            return False
        if candidate.column > rows or candidate.row > columns:
            return False
        row_major = candidate.entries[candidate.row - 1][candidate.column - 1]
        transposed = candidate.entries[candidate.column - 1][candidate.row - 1]
        return row_major != transposed

    question = _find_question(transposed_is_valid_and_different, stage=stage)
    row_major = question.entries[question.row - 1][question.column - 1]
    transposed = question.entries[question.column - 1][question.row - 1]
    assert _shape(question)[0] != _shape(question)[1]
    assert row_major != transposed
    assert int(question.answer_literal) == row_major
    assert int(question.answer_literal) != transposed
    assert f"row {question.row}, column {question.column}?" in question.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_exact_integer_grader_accepts_scenario_answers(stage):
    for i in range(20):
        question = generate_matrix_entry_scenario(f"grade-{stage}-{i}", stage=stage)
        expected = question.entries[question.row - 1][question.column - 1]
        assert int(question.answer_literal) == expected
        answer = AnswerSpec(kind="integer", value=question.answer_literal)
        result = grade_answer_spec(answer, question.answer_literal)
        assert result.correct is True
        assert result.parsed == expected
        assert result.expected == expected
        assert grade_answer_spec(answer, str(expected + 1)).correct is False
        assert grade_answer_spec(answer, str(expected - 1)).correct is False


@pytest.mark.parametrize("stage", STAGES)
def test_pinned_regression_values(stage):
    if stage == "transfer":
        question = generate_matrix_entry_scenario("pin-transfer-0", stage=stage)
        assert question == MatrixEntryQuestion(
            entries=((0, -7), (-6, 8)),
            row=1,
            column=2,
            answer_literal="-7",
            prompt=(
                "A robot's height-map grid records signed height offsets "
                "relative to zero. The grid has 2 rows and 2 columns. "
                "Row 1: [0, -7]. Row 2: [-6, 8]. "
                "Rows are numbered from 1 starting at the top, and columns are "
                "numbered from 1 starting at the left. "
                "What height offset is recorded in row 1, column 2? "
                "Give the exact integer."
            ),
        )
    else:
        question = generate_matrix_entry_scenario("pin-confirmation-0", stage=stage)
        assert question == MatrixEntryQuestion(
            entries=((9, -9, 1), (2, 0, 6)),
            row=1,
            column=3,
            answer_literal="1",
            prompt=(
                "An image filter applies a grid of signed brightness adjustments "
                "to a picture. The grid has 2 rows and 3 columns. "
                "Row 1: [9, -9, 1]. Row 2: [2, 0, 6]. "
                "Rows are numbered from 1 starting at the top, and columns are "
                "numbered from 1 starting at the left. "
                "What adjustment is applied in row 1, column 3? "
                "Give the exact integer."
            ),
        )


# --- seed validation ------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", [None, 7, b"bytes", True, ["seed"], "", "x" * 129])
def test_invalid_seeds_are_rejected(stage, seed):
    with pytest.raises(ValueError):
        generate_matrix_entry_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(stage, seed):
    with pytest.raises(ValueError):
        generate_matrix_entry_scenario(seed, stage=stage)


@pytest.mark.parametrize("stage", STAGES)
def test_seed_of_exactly_128_characters_is_accepted_and_not_truncated(stage):
    seed = "seed-" + "x" * 123
    assert len(seed) == 128
    first = generate_matrix_entry_scenario(seed, stage=stage)
    second = generate_matrix_entry_scenario(seed, stage=stage)
    assert first == second

    last_a = seed[:-1] + "a"
    last_b = seed[:-1] + "b"
    assert len(last_a) == len(last_b) == 128
    question_a = generate_matrix_entry_scenario(last_a, stage=stage)
    question_b = generate_matrix_entry_scenario(last_b, stage=stage)
    assert (
        question_a.entries,
        question_a.row,
        question_a.column,
        question_a.answer_literal,
    ) != (
        question_b.entries,
        question_b.row,
        question_b.column,
        question_b.answer_literal,
    )


@pytest.mark.parametrize("stage", STAGES)
def test_non_ascii_128_character_seed_is_accepted(stage):
    seed = "π" * 127 + "é"
    assert len(seed) == 128
    first = generate_matrix_entry_scenario(seed, stage=stage)
    second = generate_matrix_entry_scenario(seed, stage=stage)
    assert first == second


def test_scenario_stages_are_declared():
    assert SCENARIO_STAGES == STAGES
