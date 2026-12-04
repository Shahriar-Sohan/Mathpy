"""CBSE12-MAT-02I persistence tests for exact parsed matrix answers.

Contract under test:

* ``format_parsed_answer(result)`` returns ``None`` exactly when the result is
  unverified (``parsed is None``);
* a :class:`MatrixGradingResult` is persisted as a canonical matrix literal
  with exact ``str(Fraction)`` cells, comma+space between columns and
  semicolon+space between rows — parseable again by the matrix grammar;
* numeric and expression results keep the previous ``str(result.parsed)``
  persisted form;
* real disposable Store practice, review and exit persistence writes that
  canonical literal, keeps ``graded``/``verified`` flags (1/1 correct, 1/0
  wrong, 0/0 unverified), survives a reopen, and never echoes the submitted
  or authored answer in the learner-facing message;
* no public facade export is added.

Every database in this module is a fresh per-test file under ``tmp_path``.
The live ``.scratch/mathmentor.db`` is never opened.
"""
import sqlite3
from fractions import Fraction

import pytest

import mathmentor
from mathmentor.contracts import AnswerSpec
from mathmentor.grading import format_parsed_answer, grade_answer_spec
from mathmentor.matrix_grading import MatrixGradingResult
from mathmentor.matrix_literal import parse_matrix_literal
from mathmentor.store import Store

SKILL_ID = "sn.counting"
MATRIX_EXPECTED = "1, 2; 3, 4"
NOW = "2026-12-02T09:00:00Z"

# raw, correct, graded, verified, persisted parsed literal
MATRIX_CASES = [
    ("1, 2; 3, 4", 1, 1, 1, "1, 2; 3, 4"),
    ("1, 2; 3, 9", 0, 1, 0, "1, 2; 3, 9"),
    ("not a matrix", 0, 0, 0, None),
]


def _fixed_now():
    return NOW


@pytest.fixture()
def db_path(tmp_path):
    """A fresh disposable database confined to this test's ``tmp_path``."""
    path = tmp_path / "matrix_answer_persistence.db"
    assert path.parent == tmp_path
    return path


def _store(db_path):
    store = Store(db_path=db_path, clock=_fixed_now)
    assert store.db_path == db_path
    return store


def _seed_attempt(store, attempt_id, *, kind="matrix", value=MATRIX_EXPECTED,
                  attempt_kind=None):
    """Test-seed a valid answer spec on an existing generated attempt row."""
    conn = sqlite3.connect(str(store.db_path))
    try:
        with conn:
            updated = conn.execute(
                "UPDATE attempts SET answer_kind = ?, answer_value = ? WHERE id = ?",
                (kind, value, attempt_id),
            ).rowcount
            assert updated == 1
            if attempt_kind is not None:
                conn.execute(
                    "UPDATE attempts SET attempt_kind = ? WHERE id = ?",
                    (attempt_kind, attempt_id),
                )
    finally:
        conn.close()


def _seed_review_schedule(store, skill_id=SKILL_ID):
    conn = sqlite3.connect(str(store.db_path))
    try:
        with conn:
            conn.execute(
                "INSERT INTO review_schedules (skill_id, interval_index, due_date,"
                " last_evidence_utc, last_kind, seeded_at)"
                " VALUES (?, 0, '2026-12-02', NULL, NULL, ?)",
                (skill_id, NOW),
            )
    finally:
        conn.close()


def _reach_exit(store):
    session = store.start_session(capacity_minutes=60)
    for revision in (1, 2, 3):
        session = store.advance_session(session["id"], revision)
    assert session["current_stage"] == "exit"
    return session


def _seed_exit_question(store, session_id, *, value=MATRIX_EXPECTED):
    conn = sqlite3.connect(str(store.db_path))
    try:
        with conn:
            updated = conn.execute(
                "UPDATE session_exit_questions SET answer_kind = 'matrix',"
                " answer_value = ? WHERE session_id = ?",
                (value, session_id),
            ).rowcount
            assert updated == 1
    finally:
        conn.close()


# --- formatter contract -----------------------------------------------------


def test_format_parsed_answer_returns_none_exactly_for_unverified_results():
    unverified = grade_answer_spec(
        AnswerSpec(kind="matrix", value=MATRIX_EXPECTED), "not a matrix"
    )
    assert unverified.parsed is None
    assert format_parsed_answer(unverified) is None

    unparseable_numeric = grade_answer_spec(
        AnswerSpec(kind="integer", value="7"), "banana"
    )
    assert unparseable_numeric.parsed is None
    assert format_parsed_answer(unparseable_numeric) is None

    unsupported_expression = grade_answer_spec(
        AnswerSpec(kind="expression", value="x + 1"), "banana"
    )
    assert unsupported_expression.parsed is None
    assert format_parsed_answer(unsupported_expression) is None


@pytest.mark.parametrize(
    "raw, expected, stored",
    [
        ("1, 2; 3, 4", "1, 2; 3, 4", "1, 2; 3, 4"),
        (
            "0.5, 1.50; 2/4, -0.125",
            "1/2, 3/2; 0.5, -1/8",
            "1/2, 3/2; 1/2, -1/8",
        ),
        ("1, 2; 3, 9", "1, 2; 3, 4", "1, 2; 3, 9"),
    ],
)
def test_format_parsed_answer_serializes_matrix_as_canonical_parseable_literal(
    raw, expected, stored
):
    result = grade_answer_spec(AnswerSpec(kind="matrix", value=expected), raw)
    assert type(result) is MatrixGradingResult
    assert result.parsed is not None
    formatted = format_parsed_answer(result)
    assert formatted is not None
    assert formatted == stored
    assert parse_matrix_literal(formatted) == result.parsed
    assert all(type(cell) is Fraction for row in result.parsed for cell in row)


def test_format_parsed_answer_keeps_numeric_and_expression_str_semantics():
    numeric = grade_answer_spec(AnswerSpec(kind="fraction", value="3/4"), "0.75")
    assert format_parsed_answer(numeric) == str(numeric.parsed) == "3/4"

    expression = grade_answer_spec(
        AnswerSpec(kind="expression", value="x^2 + 5*x + 6"),
        "(x + 2)*(x + 3)",
    )
    assert (
        format_parsed_answer(expression)
        == str(expression.parsed)
        == "(x + 2)*(x + 3)"
    )


def test_format_parsed_answer_is_not_a_public_facade_export():
    assert "format_parsed_answer" not in mathmentor.__all__
    assert not hasattr(mathmentor, "format_parsed_answer")


# --- real Store persistence -------------------------------------------------


@pytest.mark.parametrize("raw, correct, graded, verified, stored", MATRIX_CASES)
def test_practice_matrix_answer_persists_canonically_and_survives_reopen(
    db_path, raw, correct, graded, verified, stored
):
    store = _store(db_path)
    assert store.is_eligible(SKILL_ID)
    attempt = store.create_attempt(SKILL_ID)
    _seed_attempt(store, attempt["id"])

    submitted = store.submit_attempt(attempt["id"], raw)
    assert submitted["status"] == "submitted"
    assert submitted["correct"] == correct
    assert submitted["graded"] == graded
    assert submitted["verified"] == verified
    assert submitted["parsed"] == stored
    assert raw not in submitted["message"]
    assert MATRIX_EXPECTED not in submitted["message"]

    reopened = _store(db_path)
    persisted = reopened.get_attempt(attempt["id"])
    assert persisted is not None
    assert persisted["parsed"] == stored
    assert persisted["correct"] == correct
    assert persisted["graded"] == graded
    assert persisted["verified"] == verified


@pytest.mark.parametrize("raw, correct, graded, verified, stored", MATRIX_CASES)
def test_review_matrix_answer_persists_canonically(
    db_path, raw, correct, graded, verified, stored
):
    store = _store(db_path)
    attempt = store.create_attempt(SKILL_ID)
    _seed_attempt(store, attempt["id"], attempt_kind="review")
    _seed_review_schedule(store)

    submitted = store.submit_review(attempt["id"], raw)
    assert submitted["status"] == "submitted"
    assert submitted["correct"] == correct
    assert submitted["graded"] == graded
    assert submitted["verified"] == verified
    assert submitted["parsed"] == stored
    assert raw not in submitted["message"]
    assert MATRIX_EXPECTED not in submitted["message"]

    reopened = _store(db_path)
    persisted = reopened.get_attempt(attempt["id"])
    assert persisted is not None
    assert persisted["parsed"] == stored
    assert persisted["graded"] == graded
    assert persisted["verified"] == verified


@pytest.mark.parametrize("raw, correct, graded, verified, stored", MATRIX_CASES)
def test_exit_matrix_answer_persists_canonically(
    db_path, raw, correct, graded, verified, stored
):
    store = _store(db_path)
    session = _reach_exit(store)
    _seed_exit_question(store, session["id"])

    completed = store.submit_exit_question(session["id"], session["revision"], raw)
    assert completed["status"] == "completed"
    question = store.exit_question_for(session["id"])
    assert question is not None
    assert question["status"] == "submitted"
    assert question["correct"] == correct
    assert question["graded"] == graded
    assert question["verified"] == verified
    assert question["parsed"] == stored
    assert raw not in question["message"]
    assert MATRIX_EXPECTED not in question["message"]

    reopened = _store(db_path)
    persisted = reopened.exit_question_for(session["id"])
    assert persisted is not None
    assert persisted["parsed"] == stored
    assert persisted["graded"] == graded
    assert persisted["verified"] == verified


def test_numeric_practice_persistence_keeps_previous_parsed_text(db_path):
    store = _store(db_path)
    attempt = store.create_attempt(SKILL_ID)
    _seed_attempt(store, attempt["id"], kind="fraction", value="3/4")

    submitted = store.submit_attempt(attempt["id"], "0.75")
    assert submitted["parsed"] == "3/4"
    assert submitted["graded"] == 1
    assert submitted["verified"] == 1
    persisted = _store(db_path).get_attempt(attempt["id"])
    assert persisted is not None
    assert persisted["parsed"] == "3/4"


def test_expression_practice_persistence_keeps_previous_parsed_text(db_path):
    store = _store(db_path)
    attempt = store.create_attempt(SKILL_ID)
    _seed_attempt(
        store,
        attempt["id"],
        kind="expression",
        value="x^2 + 5*x + 6",
    )

    submitted = store.submit_attempt(attempt["id"], "(x + 2)*(x + 3)")
    assert submitted["parsed"] == "(x + 2)*(x + 3)"
    assert submitted["graded"] == 1
    assert submitted["verified"] == 1
    reopened = _store(db_path).get_attempt(attempt["id"])
    assert reopened is not None
    assert reopened["parsed"] == "(x + 2)*(x + 3)"
