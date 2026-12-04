"""CBSE12-MAT-02F tests: original matrix-transpose transfer and confirmation.

Contract under test: ``generate_matrix_transpose_scenario(seed, stage=...)``
returns the exact ``MatrixTransposeQuestion`` from the deterministic
CBSE12-MAT-02B generator, drawn from a stage-tagged digest of the caller's
full seed, with only ``prompt`` replaced. The caller's nonempty 128-character
UTF-8 seed contract is unchanged and the whole seed is consumed. ``transfer``
is a robot experiment table switching its sensor and time axes;
``confirmation`` is a delivery route table reorganised from route/time to
time/route axes. Both prompts print every row label and every exact integer,
name both orientations, and ask for the transpose in the comma-column,
semicolon-row, bracket-free grammar without printing the output separately.
This original exercise maps to one nearby slice of the official CBSE Class
XII Matrices chapter, page 7; no equality, mastery or full-coverage claim is
made.
"""
import ast
import inspect
import re
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from fractions import Fraction

import pytest

import mathmentor.matrix_transpose_scenarios as scenarios_module
from mathmentor.matrix_grading import (
    STATUS_CORRECT,
    STATUS_INCORRECT,
    grade_matrix,
)
from mathmentor.matrix_literal import MAX_RAW_CHARS, parse_matrix_literal
from mathmentor.matrix_transpose import (
    MAX_DIMENSION,
    MAX_ENTRY,
    MAX_SEED_CHARS,
    MIN_DIMENSION,
    MIN_ENTRY,
    SHAPES,
    MatrixTransposeQuestion,
    generate_matrix_transpose,
)
from mathmentor.matrix_transpose_scenarios import (
    SCENARIO_STAGES,
    _scenario_seed,
    generate_matrix_transpose_scenario,
)

STAGES = ("transfer", "confirmation")


def _matrix_shape(matrix: tuple[tuple[int, ...], ...]) -> tuple[int, int]:
    return len(matrix), len(matrix[0])


def _shape(question: MatrixTransposeQuestion) -> tuple[int, int]:
    return _matrix_shape(question.entries)


def _serialize(entries: tuple[tuple[int, ...], ...]) -> str:
    return "; ".join(", ".join(str(value) for value in row) for row in entries)


def _reference_transpose(
    entries: tuple[tuple[int, ...], ...]
) -> tuple[tuple[int, ...], ...]:
    """Independent transpose built by zipping source columns into rows."""
    return tuple(tuple(column) for column in zip(*entries))


def _is_symmetric(entries: tuple[tuple[int, ...], ...]) -> bool:
    rows = len(entries)
    columns = len(entries[0])
    if rows != columns:
        return False
    return all(
        entries[row][column] == entries[column][row]
        for row in range(rows)
        for column in range(columns)
    )


def _rendered_rows(entries: tuple[tuple[int, ...], ...]) -> str:
    return " ".join(
        f"Row {index}: {', '.join(str(value) for value in values)}."
        for index, values in enumerate(entries, start=1)
    )


def expected_prompt(
    stage: str, entries: tuple[tuple[int, ...], ...]
) -> str:
    """Exact original scenario wording for one stage."""
    rows = len(entries)
    columns = len(entries[0])
    if stage == "transfer":
        lead = (
            "A robot experiment records signed sensor readings in a table. "
            "Each row is one sensor and each column is one time step. "
            f"The table has {rows} rows and {columns} columns. "
        )
        reorientation = (
            "The table is reorganised from one row per sensor and one column "
            "per time step to one row per time step and one column per sensor. "
        )
    else:
        lead = (
            "A delivery route table records signed time adjustments relative "
            "to the planned schedule. Each row is one route and each column "
            f"is one time slot. The table has {rows} rows and {columns} columns. "
        )
        reorientation = (
            "The table is reorganised from one row per route and one column "
            "per time slot to one row per time slot and one column per route. "
        )
    return (
        f"{lead}{_rendered_rows(entries)} {reorientation}"
        "What is the transposed table? "
        "Write the transpose with a comma between columns, a semicolon "
        "between rows, and no brackets."
    )


def _find_question(
    predicate, *, stage: str, limit: int = 600
) -> MatrixTransposeQuestion:
    for i in range(limit):
        question = generate_matrix_transpose_scenario(
            f"find-{stage}-{i}", stage=stage
        )
        if predicate(question):
            return question
    raise AssertionError(
        f"no matching question in {limit} deterministic {stage} seeds"
    )


# --- question shape and stage handling ---------------------------------------


def test_question_keeps_the_exact_frozen_dataclass_contract():
    question = generate_matrix_transpose_scenario("frozen", stage="transfer")
    assert is_dataclass(question)
    assert isinstance(question, MatrixTransposeQuestion)
    assert [field.name for field in fields(question)] == [
        "entries",
        "expected_transpose",
        "answer_literal",
        "prompt",
    ]
    with pytest.raises(FrozenInstanceError):
        setattr(question, "entries", ())
    assert isinstance(question.entries, tuple)
    assert all(isinstance(row, tuple) for row in question.entries)
    assert all(type(value) is int for row in question.entries for value in row)
    assert isinstance(question.expected_transpose, tuple)
    assert all(isinstance(row, tuple) for row in question.expected_transpose)
    assert all(
        type(value) is int
        for row in question.expected_transpose
        for value in row
    )
    assert type(question.answer_literal) is str
    assert type(question.prompt) is str


def test_scenario_stages_are_declared():
    assert SCENARIO_STAGES == STAGES


def test_stage_tag_separates_the_underlying_draw():
    pairs = [
        (
            generate_matrix_transpose_scenario(f"separate-{i}", stage="transfer"),
            generate_matrix_transpose_scenario(
                f"separate-{i}", stage="confirmation"
            ),
        )
        for i in range(40)
    ]
    assert any(
        (
            transfer.entries,
            transfer.expected_transpose,
            transfer.answer_literal,
        )
        != (
            confirmation.entries,
            confirmation.expected_transpose,
            confirmation.answer_literal,
        )
        for transfer, confirmation in pairs
    )


@pytest.mark.parametrize("stage", STAGES)
def test_scenario_draw_is_domain_separated_from_the_practice_generator(stage):
    assert any(
        (
            generate_matrix_transpose_scenario(f"domain-{i}", stage=stage).entries,
            generate_matrix_transpose_scenario(
                f"domain-{i}", stage=stage
            ).expected_transpose,
        )
        != (
            generate_matrix_transpose(f"domain-{i}").entries,
            generate_matrix_transpose(f"domain-{i}").expected_transpose,
        )
        for i in range(40)
    )


@pytest.mark.parametrize("stage", STAGES)
def test_same_seed_and_stage_are_deterministic(stage):
    first = generate_matrix_transpose_scenario("stable-seed", stage=stage)
    second = generate_matrix_transpose_scenario("stable-seed", stage=stage)
    assert first == second
    assert first.prompt == second.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_only_the_prompt_is_replaced(stage):
    seed = f"replace-{stage}"
    question = generate_matrix_transpose_scenario(seed, stage=stage)
    exact = generate_matrix_transpose(_scenario_seed(seed, stage))
    assert isinstance(question, MatrixTransposeQuestion)
    assert question == replace(exact, prompt=question.prompt)
    assert question.entries == exact.entries
    assert question.expected_transpose == exact.expected_transpose
    assert question.answer_literal == exact.answer_literal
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
        0,
        True,
        b"transfer",
        ["transfer"],
        ("transfer",),
        object(),
    ],
)
def test_other_stages_are_rejected(stage):
    with pytest.raises(ValueError) as excinfo:
        generate_matrix_transpose_scenario("stage-seed", stage=stage)
    assert "stage" in str(excinfo.value)


def test_stage_is_keyword_only():
    with pytest.raises(TypeError):
        generate_matrix_transpose_scenario("stage-seed", "transfer")


def test_public_signature_is_seed_plus_keyword_only_stage():
    signature = inspect.signature(generate_matrix_transpose_scenario)
    assert list(signature.parameters) == ["seed", "stage"]
    assert (
        signature.parameters["seed"].kind
        is inspect.Parameter.POSITIONAL_OR_KEYWORD
    )
    assert signature.parameters["stage"].kind is inspect.Parameter.KEYWORD_ONLY
    assert signature.return_annotation in (
        "MatrixTransposeQuestion",
        MatrixTransposeQuestion,
    )


# --- prompt wording -----------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_uses_the_exact_stage_wording_and_prints_every_row_once(stage):
    for i in range(40):
        question = generate_matrix_transpose_scenario(
            f"prompt-{stage}-{i}", stage=stage
        )
        prompt = question.prompt
        rows, columns = _shape(question)
        assert prompt.strip() == prompt
        assert prompt == expected_prompt(stage, question.entries)
        assert f"The table has {rows} rows and {columns} columns." in prompt
        for index, values in enumerate(question.entries, start=1):
            rendered = f"Row {index}: {', '.join(str(value) for value in values)}."
            assert prompt.count(rendered) == 1
        # Exactly the source rows are printed, never a second output grid.
        assert len(re.findall(r"Row \d+:", prompt)) == rows
        assert prompt.count("What is the transposed table?") == 1
        assert "a comma between columns" in prompt
        assert "a semicolon between rows" in prompt
        assert "no brackets" in prompt
        assert "[" not in prompt
        assert "]" not in prompt
        assert ";" not in prompt
        assert "\\" not in prompt
        assert "$" not in prompt
        assert "=" not in prompt
        # The canonical practice wording is not reused.
        assert "A matrix has" not in prompt
        assert "What is its transpose?" not in prompt
        practice = generate_matrix_transpose(_scenario_seed(
            f"prompt-{stage}-{i}", stage
        ))
        assert prompt != practice.prompt


def test_transfer_prompt_is_a_robot_sensor_by_time_experiment():
    question = generate_matrix_transpose_scenario(
        "transfer-copy", stage="transfer"
    )
    lowered = question.prompt.lower()
    assert "robot experiment" in lowered
    assert "signed sensor readings" in lowered
    assert "each row is one sensor" in lowered
    assert "one column per time step" in lowered
    assert "one row per time step" in lowered
    assert "one column per sensor" in lowered
    assert "route" not in lowered
    assert "time slot" not in lowered
    assert "delivery" not in lowered


def test_confirmation_prompt_is_a_route_by_time_delivery_table():
    question = generate_matrix_transpose_scenario(
        "confirmation-copy", stage="confirmation"
    )
    lowered = question.prompt.lower()
    assert "delivery route table" in lowered
    assert "signed time adjustments" in lowered
    assert "planned schedule" in lowered
    assert "each row is one route" in lowered
    assert "one column per time slot" in lowered
    assert "one row per time slot" in lowered
    assert "one column per route" in lowered
    assert "sensor" not in lowered
    assert "time step" not in lowered
    assert "robot" not in lowered


def test_both_modes_use_distinct_wording():
    transfer = generate_matrix_transpose_scenario(
        "same-seed", stage="transfer"
    )
    confirmation = generate_matrix_transpose_scenario(
        "same-seed", stage="confirmation"
    )
    assert transfer.prompt != confirmation.prompt


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_does_not_disclose_the_output_separately(stage):
    for i in range(40):
        question = generate_matrix_transpose_scenario(
            f"reveal-{stage}-{i}", stage=stage
        )
        prompt = question.prompt
        rows, columns = _shape(question)
        lowered = prompt.lower()

        # The serialized transpose uses semicolons, and the prompt has none.
        assert question.answer_literal not in prompt
        assert ";" not in prompt
        assert "transpose:" not in lowered
        assert "answer is" not in lowered
        assert "transpose is" not in lowered
        assert "the output" not in lowered

        # Removing the labelled source rows and their values leaves only the
        # two dimension numbers: no extra numeric output is printed anywhere.
        remainder = prompt
        for index, values in enumerate(question.entries, start=1):
            rendered = f"Row {index}: {', '.join(str(value) for value in values)}."
            assert remainder.count(rendered) == 1
            remainder = remainder.replace(rendered, "", 1)
        assert re.findall(r"-?[0-9]+", remainder) == [str(rows), str(columns)]

        # The displayed values are the source matrix exactly, once each.
        displayed = [
            tuple(int(value) for value in match.group(2).split(", "))
            for match in re.finditer(r"Row (\d+): ([-0-9, ]+)\.", prompt)
        ]
        assert displayed == list(question.entries)


@pytest.mark.parametrize("stage", STAGES)
def test_prompt_makes_no_official_question_or_coverage_claim(stage):
    question = generate_matrix_transpose_scenario(
        f"provenance-{stage}", stage=stage
    )
    lowered = question.prompt.lower()
    for word in (
        "cbse",
        "ncert",
        "syllabus",
        "exam",
        "board",
        "chapter",
        "textbook",
        "official",
        "page",
        "coverage",
        "covered",
        "mastery",
        "marking scheme",
    ):
        assert word not in lowered


# --- exact transpose, dimensions and orientation -----------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_dimensions_and_orientation_are_exact_and_independently_computed(stage):
    for i in range(250):
        question = generate_matrix_transpose_scenario(
            f"orientation-{stage}-{i}", stage=stage
        )
        rows, columns = _shape(question)
        assert MIN_DIMENSION <= rows <= MAX_DIMENSION
        assert MIN_DIMENSION <= columns <= MAX_DIMENSION
        assert (rows, columns) in SHAPES
        assert len({len(row) for row in question.entries}) == 1
        assert len({len(row) for row in question.expected_transpose}) == 1

        # The transpose swaps the two dimensions rather than reusing them.
        assert _matrix_shape(question.expected_transpose) == (columns, rows)
        assert question.expected_transpose == _reference_transpose(
            question.entries
        )
        assert tuple(zip(*question.expected_transpose)) == question.entries

        for row in range(rows):
            for column in range(columns):
                assert (
                    question.expected_transpose[column][row]
                    == question.entries[row][column]
                )
        # Every source row becomes one transpose column in the same order.
        for row_index, values in enumerate(question.entries):
            assert tuple(
                question.expected_transpose[column][row_index]
                for column in range(columns)
            ) == values

        # Entries are exact bounded integers on both sides, with the same
        # multiset of values (the transpose only moves them).
        for row in question.entries:
            for value in row:
                assert type(value) is int
                assert MIN_ENTRY <= value <= MAX_ENTRY
        for row in question.expected_transpose:
            for value in row:
                assert type(value) is int
                assert MIN_ENTRY <= value <= MAX_ENTRY
        assert sorted(
            value for row in question.entries for value in row
        ) == sorted(
            value for row in question.expected_transpose for value in row
        )


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("shape", [(2, 3), (3, 2)])
def test_rectangular_cases_reverse_dimensions_and_copy_is_never_accepted(
    stage, shape
):
    question = _find_question(lambda candidate: _shape(candidate) == shape, stage=stage)
    assert _shape(question) == shape
    assert _matrix_shape(question.expected_transpose) == (shape[1], shape[0])
    assert question.expected_transpose == _reference_transpose(question.entries)
    assert question.expected_transpose != question.entries
    assert question.answer_literal != _serialize(question.entries)

    copied = grade_matrix(
        _serialize(question.entries), question.answer_literal
    )
    assert copied.correct is False
    assert copied.status == STATUS_INCORRECT
    assert "shape" in copied.message.lower()

    exact = grade_matrix(question.answer_literal, question.answer_literal)
    assert exact.correct is True
    assert exact.status == STATUS_CORRECT


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("shape", [(2, 2), (3, 3)])
def test_square_cases_are_never_symmetric_and_copy_is_never_accepted(
    stage, shape
):
    question = _find_question(lambda candidate: _shape(candidate) == shape, stage=stage)
    assert _shape(question) == shape
    assert _matrix_shape(question.expected_transpose) == shape
    assert _is_symmetric(question.entries) is False
    assert question.expected_transpose == _reference_transpose(question.entries)
    assert question.expected_transpose != question.entries
    assert question.answer_literal != _serialize(question.entries)

    copied = grade_matrix(
        _serialize(question.entries), question.answer_literal
    )
    assert copied.correct is False
    assert copied.status == STATUS_INCORRECT
    assert "entr" in copied.message.lower()

    exact = grade_matrix(question.answer_literal, question.answer_literal)
    assert exact.correct is True
    assert exact.status == STATUS_CORRECT


@pytest.mark.parametrize("stage", STAGES)
def test_copying_the_displayed_rows_never_matches_for_any_shape(stage):
    for i in range(600):
        question = generate_matrix_transpose_scenario(
            f"copy-{stage}-{i}", stage=stage
        )
        assert question.answer_literal != _serialize(question.entries)
        result = grade_matrix(
            _serialize(question.entries), question.answer_literal
        )
        assert result.correct is False
        assert result.status == STATUS_INCORRECT


# --- exact answer grammar and grader -----------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_answer_literal_roundtrips_through_the_exact_matrix_parser(stage):
    for i in range(150):
        question = generate_matrix_transpose_scenario(
            f"literal-{stage}-{i}", stage=stage
        )
        expected = question.expected_transpose
        rows = len(expected)
        columns = len(expected[0])
        assert question.answer_literal == _serialize(expected)
        assert len(question.answer_literal) <= MAX_RAW_CHARS
        assert "[" not in question.answer_literal
        assert "]" not in question.answer_literal
        assert question.answer_literal.count(";") == rows - 1
        assert question.answer_literal.count(",") == rows * (columns - 1)

        parsed = parse_matrix_literal(question.answer_literal)
        assert parsed == tuple(
            tuple(Fraction(value) for value in row) for row in expected
        )
        assert len(parsed) == rows
        assert {len(row) for row in parsed} == {columns}
        assert parsed != parse_matrix_literal(_serialize(question.entries))


@pytest.mark.parametrize("stage", STAGES)
def test_exact_grader_accepts_expected_and_rejects_near_misses(stage):
    for i in range(30):
        question = generate_matrix_transpose_scenario(
            f"grade-{stage}-{i}", stage=stage
        )
        expected = tuple(
            tuple(Fraction(value) for value in row)
            for row in question.expected_transpose
        )
        result = grade_matrix(question.answer_literal, question.answer_literal)
        assert result.correct is True
        assert result.status == STATUS_CORRECT
        assert result.parsed == expected
        assert result.expected == expected

        # The same cells written as exact fractions are still correct.
        equivalent = "; ".join(
            ", ".join(f"{value}/1" for value in row)
            for row in question.expected_transpose
        )
        assert grade_matrix(equivalent, question.answer_literal).correct is True

        # Change exactly one cell: a near miss is never accepted.
        mutable = [list(row) for row in question.expected_transpose]
        first = mutable[0][0]
        mutable[0][0] = first + 1 if first < MAX_ENTRY else first - 1
        assert mutable[0][0] != first
        near_miss = _serialize(tuple(tuple(row) for row in mutable))
        wrong = grade_matrix(near_miss, question.answer_literal)
        assert wrong.correct is False
        assert wrong.status == STATUS_INCORRECT


# --- deterministic variation -------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_different_seeds_vary(stage):
    questions = [
        generate_matrix_transpose_scenario(f"vary-{stage}-{i}", stage=stage)
        for i in range(80)
    ]
    assert len({question.entries for question in questions}) > 1
    assert len({question.expected_transpose for question in questions}) > 1
    assert len({question.answer_literal for question in questions}) > 1
    assert len({question.prompt for question in questions}) > 1


# --- seed validation ---------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    "seed",
    [
        None,
        7,
        b"bytes",
        True,
        1.5,
        ["seed"],
        ("seed",),
        object(),
        "",
        "x" * (MAX_SEED_CHARS + 1),
    ],
)
def test_invalid_seeds_are_rejected(stage, seed):
    with pytest.raises(ValueError) as excinfo:
        generate_matrix_transpose_scenario(seed, stage=stage)
    assert "seed" in str(excinfo.value)


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("seed", ["\ud800", "ok\udfff"])
def test_seed_must_be_valid_utf8(stage, seed):
    with pytest.raises(ValueError) as excinfo:
        generate_matrix_transpose_scenario(seed, stage=stage)
    assert "UTF-8" in str(excinfo.value)


@pytest.mark.parametrize("stage", STAGES)
def test_scenario_seed_is_deterministic_bounded_and_stage_separated(stage):
    value = _scenario_seed("abc", stage)
    assert len(value) == 64
    assert re.fullmatch(r"[0-9a-f]{64}", value)
    assert value != "abc"
    assert value == _scenario_seed("abc", stage)
    assert 0 < len(value) <= MAX_SEED_CHARS


def test_scenario_seed_differs_between_stages():
    assert _scenario_seed("abc", "transfer") != _scenario_seed(
        "abc", "confirmation"
    )


@pytest.mark.parametrize("stage", STAGES)
def test_seed_of_exactly_128_characters_is_accepted_and_not_truncated(stage):
    seed = "seed-" + "x" * 123
    assert len(seed) == MAX_SEED_CHARS
    first = generate_matrix_transpose_scenario(seed, stage=stage)
    second = generate_matrix_transpose_scenario(seed, stage=stage)
    assert first == second

    variants = [seed[:-1] + suffix for suffix in ("a", "b", "c", "d")]
    scenario_seeds = {_scenario_seed(variant, stage) for variant in variants}
    assert len(scenario_seeds) == len(variants)
    draws = []
    for variant in variants:
        question = generate_matrix_transpose_scenario(variant, stage=stage)
        draws.append(
            (
                question.entries,
                question.expected_transpose,
                question.answer_literal,
            )
        )
    assert len(set(draws)) > 1


@pytest.mark.parametrize("stage", STAGES)
def test_non_ascii_128_character_seed_is_accepted(stage):
    seed = "π" * 127 + "é"
    assert len(seed) == MAX_SEED_CHARS
    first = generate_matrix_transpose_scenario(seed, stage=stage)
    second = generate_matrix_transpose_scenario(seed, stage=stage)
    assert first == second
    assert _shape(first) in SHAPES


# --- pinned regression values ------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_pinned_regression_values(stage):
    if stage == "transfer":
        question = generate_matrix_transpose_scenario(
            "pin-transfer-0", stage=stage
        )
        assert question == MatrixTransposeQuestion(
            entries=((0, -2, 1), (-7, 0, -9)),
            expected_transpose=((0, -7), (-2, 0), (1, -9)),
            answer_literal="0, -7; -2, 0; 1, -9",
            prompt=(
                "A robot experiment records signed sensor readings in a table. "
                "Each row is one sensor and each column is one time step. "
                "The table has 2 rows and 3 columns. "
                "Row 1: 0, -2, 1. Row 2: -7, 0, -9. "
                "The table is reorganised from one row per sensor and one "
                "column per time step to one row per time step and one column "
                "per sensor. "
                "What is the transposed table? Write the transpose with a "
                "comma between columns, a semicolon between rows, and no "
                "brackets."
            ),
        )
    else:
        question = generate_matrix_transpose_scenario(
            "pin-confirmation-0", stage=stage
        )
        assert question == MatrixTransposeQuestion(
            entries=((9, -8, 0), (8, 7, -9)),
            expected_transpose=((9, 8), (-8, 7), (0, -9)),
            answer_literal="9, 8; -8, 7; 0, -9",
            prompt=(
                "A delivery route table records signed time adjustments "
                "relative to the planned schedule. Each row is one route and "
                "each column is one time slot. The table has 2 rows and 3 "
                "columns. "
                "Row 1: 9, -8, 0. Row 2: 8, 7, -9. "
                "The table is reorganised from one row per route and one "
                "column per time slot to one row per time slot and one column "
                "per route. "
                "What is the transposed table? Write the transpose with a "
                "comma between columns, a semicolon between rows, and no "
                "brackets."
            ),
        )


# --- module purity ------------------------------------------------------------


def test_scenario_module_is_unwired_and_imports_only_the_generator():
    source = inspect.getsource(scenarios_module)
    tree = ast.parse(source)
    imported = set()
    imported_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
            imported_names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported_names.update(alias.name for alias in node.names)
    assert imported == {
        "__future__",
        "hashlib",
        "dataclasses",
        "typing",
        "mathmentor.matrix_transpose",
    }
    assert imported_names == {
        "annotations",
        "hashlib",
        "replace",
        "Literal",
        "MAX_SEED_CHARS",
        "MatrixTransposeQuestion",
        "generate_matrix_transpose",
    }
    for forbidden in (
        "fastapi",
        "sqlite",
        "sqlalchemy",
        "subprocess",
        "requests",
        "random",
        "mathmentor.checkpoints",
        "mathmentor.content",
        "mathmentor.graph",
        "mathmentor.api",
        "mathmentor.store",
        "mathmentor.registry",
    ):
        assert forbidden not in imported

    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert names.isdisjoint({"eval", "exec", "compile", "__import__", "float"})
    lowered = source.lower()
    for forbidden in ("random.", "subprocess", "sqlite", "requests", "http"):
        assert forbidden not in lowered
