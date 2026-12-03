"""TDD tests for the EXAM02 raw-response submission adapter.

Contract under test:
* input is a trusted :class:`Exam`, trusted private ``AnswerSpec`` keys for
  auto-gradeable items, and a mapping of item id to raw learner *string*;
* the adapter classifies each response through the existing verifier and
  returns the existing :class:`ExamScore` from ``score_exam`` — it never
  re-implements verification, marking arithmetic or aggregation;
* missing/blank responses are ``unanswered``;
* parseable/verifiable answers are ``verified``; parseable mismatches
  (including expression domain/exclusion mismatches) are ``incorrect``;
* unparseable/unsupported non-blank answers are ``unverified`` and never
  penalised;
* manual rubric items stay ``unverified`` when non-blank (no invented
  awards) and ``unanswered`` when blank;
* unknown ids, missing/extra auto keys, client-supplied structured statuses
  and malformed trusted answer keys are rejected loudly; a bad key never
  penalises the learner;
* the definition-only check is shared with callers that must validate an
  exam and its keys before any responses exist;
* raw learner input is length-bounded before the verifier is invoked.
"""
from fractions import Fraction

import pytest

from mathmentor import exam_submission as exam_submission_module
from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import (
    Exam,
    ExamItem,
    ExamScore,
    MarkingRule,
    RubricCriterion,
)
from mathmentor.exam_submission import (
    MAX_RESPONSE_CHARS,
    ExamSubmissionError,
    grade_exam_submission,
    validate_exam_definition,
)


# --- fixtures / helpers -----------------------------------------------------

def _item(item_id, marks, rule, topic="algebra"):
    return ExamItem(item_id=item_id, topic=topic, marks=marks, rule=rule)


def _exam(*items):
    return Exam(items=tuple(items))


def _rubric_rule():
    return MarkingRule.rubric(
        (
            RubricCriterion("method", 2),
            RubricCriterion("answer", 2),
            RubricCriterion("presentation", 1),
        )
    )


def _rubric_item(item_id="manual", topic="proof"):
    return _item(item_id, 5, _rubric_rule(), topic=topic)


def _auto_item(item_id="q1", marks=2, rule=None, topic="algebra"):
    return _item(item_id, marks, rule or MarkingRule.full_credit(), topic=topic)


def _topics(result):
    return {score.topic: score for score in result.topics}


def _mixed_exam():
    return _exam(
        _auto_item("int-ok", 2, topic="algebra"),
        _auto_item("frac-wrong", 2, MarkingRule.penalty("1/2"), topic="algebra"),
        _auto_item("expr-ok", 3, topic="calculus"),
        _auto_item("expr-domain", 2, MarkingRule.penalty(1), topic="calculus"),
        _auto_item("numeric-garbage", 4, topic="algebra"),
        _auto_item("missing", 2, topic="geometry"),
        _auto_item("blank", 3, MarkingRule.penalty(1), topic="geometry"),
        _rubric_item("rubric-nonblank", topic="proof"),
        _rubric_item("rubric-blank", topic="proof"),
    )


def _mixed_specs():
    return {
        "int-ok": AnswerSpec("integer", "12"),
        "frac-wrong": AnswerSpec("fraction", "3/4"),
        "expr-ok": AnswerSpec("expression", "x^2 + 2*x + 1"),
        "expr-domain": AnswerSpec("expression", "(x^2 - 1)/(x - 1)"),
        "numeric-garbage": AnswerSpec("integer", "5"),
        "missing": AnswerSpec("integer", "7"),
        "blank": AnswerSpec("fraction", "1/2"),
    }


def _mixed_responses():
    return {
        "int-ok": "12",
        "frac-wrong": "1/4",
        "expr-ok": "(x + 1)^2",
        "expr-domain": "x + 1",
        "numeric-garbage": "1e3",
        "blank": "   \n\t ",
        "rubric-nonblank": "A written derivation.",
        # "missing" is omitted entirely.
        # "rubric-blank" is omitted entirely.
    }


# --- end-to-end classification / existing ExamScore -------------------------

def test_mixed_exam_grades_raw_responses_into_the_existing_exam_score():
    result = grade_exam_submission(
        _mixed_exam(), _mixed_specs(), _mixed_responses()
    )

    assert type(result) is ExamScore
    assert [score.item_id for score in result.items] == [
        "int-ok",
        "frac-wrong",
        "expr-ok",
        "expr-domain",
        "numeric-garbage",
        "missing",
        "blank",
        "rubric-nonblank",
        "rubric-blank",
    ]
    assert [score.status for score in result.items] == [
        "verified",
        "incorrect",
        "verified",
        "incorrect",
        "unverified",
        "unanswered",
        "unanswered",
        "unverified",
        "unanswered",
    ]
    assert [score.awarded_marks for score in result.items] == [
        Fraction(2),
        Fraction(-1, 2),
        Fraction(3),
        Fraction(-1),
        Fraction(0),
        Fraction(0),
        Fraction(0),
        Fraction(0),
        Fraction(0),
    ]

    assert result.available_marks == Fraction(28)
    assert result.awarded_marks == Fraction(7, 2)
    assert result.item_count == 9
    assert result.verified_count == 2
    assert result.partial_count == 0
    assert result.incorrect_count == 2
    assert result.unanswered_count == 3
    assert result.unverified_count == 2
    assert result.unverified_marks == Fraction(9)

    topics = _topics(result)
    assert [score.topic for score in result.topics] == [
        "algebra",
        "calculus",
        "geometry",
        "proof",
    ]

    algebra = topics["algebra"]
    assert algebra.available_marks == Fraction(8)
    assert algebra.awarded_marks == Fraction(3, 2)
    assert algebra.item_count == 3
    assert algebra.verified_count == 1
    assert algebra.incorrect_count == 1
    assert algebra.unverified_count == 1
    assert algebra.unanswered_count == 0
    assert algebra.unverified_marks == Fraction(4)

    calculus = topics["calculus"]
    assert calculus.available_marks == Fraction(5)
    assert calculus.awarded_marks == Fraction(2)
    assert calculus.verified_count == 1
    assert calculus.incorrect_count == 1

    geometry = topics["geometry"]
    assert geometry.available_marks == Fraction(5)
    assert geometry.awarded_marks == Fraction(0)
    assert geometry.unanswered_count == 2

    proof = topics["proof"]
    assert proof.available_marks == Fraction(10)
    assert proof.awarded_marks == Fraction(0)
    assert proof.unverified_count == 1
    assert proof.unanswered_count == 1
    assert proof.unverified_marks == Fraction(5)

    # The result carries scored outcomes only — never the trusted keys or
    # verifier messages.
    assert "x^2 + 2*x + 1" not in repr(result)
    assert "(x^2 - 1)/(x - 1)" not in repr(result)


def test_missing_and_blank_responses_are_unanswered():
    exam = _exam(_auto_item("q1"), _auto_item("q2", 3, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "1"), "q2": AnswerSpec("integer", "2")},
        {"q1": "", "q2": " \t\n "},
    )

    assert [score.status for score in result.items] == ["unanswered", "unanswered"]
    assert result.awarded_marks == Fraction(0)
    assert result.unanswered_count == 2
    assert result.incorrect_count == 0
    assert result.unverified_count == 0


def test_parseable_numeric_mismatch_is_incorrect_and_penalised():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty("1/2")))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "12")},
        {"q1": "11"},
    )

    assert result.items[0].status == "incorrect"
    assert result.items[0].awarded_marks == Fraction(-1, 2)
    assert result.incorrect_count == 1


def test_unparseable_numeric_is_unverified_and_never_penalised():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "5")},
        {"q1": "1e3"},
    )

    assert result.items[0].status == "unverified"
    assert result.items[0].awarded_marks == Fraction(0)
    assert result.awarded_marks == Fraction(0)
    assert result.incorrect_count == 0
    assert result.unverified_count == 1
    assert result.unverified_marks == Fraction(2)


@pytest.mark.parametrize(
    "raw",
    [
        "garbage!!",
        "1/(x - x)",  # structurally degenerate denominator: unsupported
        "x^21",  # verifier bound: unsupported
    ],
)
def test_unsupported_expression_is_unverified_and_never_penalised(raw):
    exam = _exam(
        _auto_item(
            "q1", 2, MarkingRule.penalty(1), topic="algebra"
        )
    )
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("expression", "x + 1")},
        {"q1": raw},
    )

    assert result.items[0].status == "unverified"
    assert result.items[0].awarded_marks == Fraction(0)
    assert result.incorrect_count == 0
    assert result.unverified_marks == Fraction(2)


def test_equivalent_expression_is_verified():
    exam = _exam(_auto_item("q1", 3))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("expression", "x^2 + 2*x + 1")},
        {"q1": "(x + 1)^2"},
    )

    assert result.items[0].status == "verified"
    assert result.items[0].awarded_marks == Fraction(3)


@pytest.mark.parametrize(
    "expected, raw",
    [
        # Same rational function, but the authored form excludes x = 1.
        ("(x^2 - 1)/(x - 1)", "x + 1"),
        # Same function, but the authored form excludes x = 0.
        ("x/x", "1"),
        # Same function, but the authored form excludes x = 1.
        ("0/(x - 1)", "0"),
    ],
)
def test_expression_domain_exclusion_mismatch_is_incorrect(expected, raw):
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("expression", expected)},
        {"q1": raw},
    )

    assert result.items[0].status == "incorrect"
    assert result.items[0].awarded_marks == Fraction(-1)
    assert result.incorrect_count == 1
    assert result.unverified_count == 0


def test_expanded_expression_intent_is_honoured():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    spec = AnswerSpec("expression", "x^2 + 2*x + 1", intent="expanded")

    verified = grade_exam_submission(exam, {"q1": spec}, {"q1": "x^2 + 2*x + 1"})
    assert verified.items[0].status == "verified"
    assert verified.items[0].awarded_marks == Fraction(2)

    unexpanded = grade_exam_submission(exam, {"q1": spec}, {"q1": "(x + 1)^2"})
    assert unexpanded.items[0].status == "incorrect"
    assert unexpanded.items[0].awarded_marks == Fraction(-1)


def test_status_like_raw_strings_are_not_trusted():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "12")},
        {"q1": "verified"},
    )

    assert result.items[0].status == "unverified"
    assert result.items[0].awarded_marks == Fraction(0)
    assert result.verified_count == 0
    assert result.incorrect_count == 0


def test_negative_exam_total_and_manual_pending_are_preserved():
    exam = _exam(
        _auto_item("q1", 1, MarkingRule.penalty(1)),
        _auto_item("q2", 1, MarkingRule.penalty(1)),
        _rubric_item("q3"),
    )
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "1"), "q2": AnswerSpec("integer", "1")},
        {"q1": "2", "q2": "3", "q3": "Attempted working."},
    )

    assert [score.status for score in result.items] == [
        "incorrect",
        "incorrect",
        "unverified",
    ]
    assert [score.awarded_marks for score in result.items] == [
        Fraction(-1),
        Fraction(-1),
        Fraction(0),
    ]
    assert result.available_marks == Fraction(7)
    assert result.awarded_marks == Fraction(-2)
    assert result.incorrect_count == 2
    assert result.unverified_count == 1
    assert result.partial_count == 0
    assert result.unverified_marks == Fraction(5)


# --- manual rubric items ----------------------------------------------------

def test_manual_rubric_items_never_invent_awards():
    exam = _exam(_rubric_item("q1"), _rubric_item("q2"))
    result = grade_exam_submission(exam, {}, {"q1": "A written proof."})

    assert [score.status for score in result.items] == ["unverified", "unanswered"]
    assert [score.awarded_marks for score in result.items] == [
        Fraction(0),
        Fraction(0),
    ]
    assert result.partial_count == 0
    assert result.verified_count == 0
    assert result.incorrect_count == 0
    assert result.unanswered_count == 1
    assert result.unverified_count == 1
    assert result.unverified_marks == Fraction(5)


def test_an_all_manual_exam_needs_no_answer_specs():
    result = grade_exam_submission(_exam(_rubric_item()), {}, {})
    assert result.items[0].status == "unanswered"
    assert result.awarded_marks == Fraction(0)


# --- shared trusted-definition validation -----------------------------------

def test_validate_exam_definition_accepts_manual_only_and_auto_exams():
    validate_exam_definition(_exam(_rubric_item("q1")), {})
    validate_exam_definition(
        _exam(_auto_item("q1")), {"q1": AnswerSpec("integer", "1")}
    )


def test_validate_exam_definition_rejects_a_non_exam_or_non_mapping():
    with pytest.raises(ExamSubmissionError, match="[Ee]xam"):
        validate_exam_definition("not an exam", {})
    with pytest.raises(ExamSubmissionError, match="[Mm]apping"):
        validate_exam_definition(_exam(_auto_item("q1")), ["q1"])


@pytest.mark.parametrize(
    "specs",
    [
        {},  # missing key for an auto-gradeable item
        {"q1": "not-an-answer-spec"},
        {"q1": AnswerSpec("integer", "not-a-number")},
        {"q1": AnswerSpec("integer", "1"), "ghost": AnswerSpec("integer", "2")},
    ],
)
def test_validate_exam_definition_rejects_bad_keys_without_responses(specs):
    with pytest.raises(ExamSubmissionError):
        validate_exam_definition(_exam(_auto_item("q1")), specs)


def test_validate_exam_definition_rejects_a_key_for_a_manual_item():
    with pytest.raises(ExamSubmissionError, match="[Mm]anual|[Rr]ubric"):
        validate_exam_definition(
            _exam(_rubric_item("q1")), {"q1": AnswerSpec("integer", "1")}
        )


# --- untrusted input validation ---------------------------------------------

def test_unknown_response_ids_are_rejected_even_when_blank():
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="[Uu]nknown response"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "1")},
            {"ghost": ""},
        )


def test_unknown_answer_spec_ids_are_rejected():
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="[Uu]nknown answer spec"):
        grade_exam_submission(
            exam,
            {
                "q1": AnswerSpec("integer", "1"),
                "ghost": AnswerSpec("integer", "2"),
            },
            {"q1": "1"},
        )


def test_missing_auto_answer_key_is_rejected():
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="[Mm]issing answer spec"):
        grade_exam_submission(exam, {}, {"q1": "1"})


def test_answer_spec_for_a_manual_rubric_item_is_rejected():
    exam = _exam(_rubric_item("q1"))
    with pytest.raises(ExamSubmissionError, match="[Mm]anual|[Rr]ubric"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "1")},
            {"q1": "A written proof."},
        )


@pytest.mark.parametrize(
    "forged",
    [
        {"status": "verified", "marks": 2},
        {"status": "incorrect"},
        ["verified"],
        1,
        True,
        None,
        b"12",
    ],
)
def test_client_supplied_structured_statuses_or_marks_are_rejected(forged):
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="raw string"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "12")},
            {"q1": forged},
        )


@pytest.mark.parametrize(
    "spec",
    [
        "not-an-answer-spec",
        AnswerSpec("integer", "not-a-number"),
        AnswerSpec("integer", "1/0"),
        AnswerSpec("integer", 5),  # nonsense value type despite the type hint
        AnswerSpec("mystery", "1"),  # unsupported kind
        AnswerSpec("expression", ""),
        AnswerSpec("expression", "garbage!!"),
        # A non-expanded key cannot satisfy the authored expanded intent.
        AnswerSpec("expression", "(x + 1)^2", intent="expanded"),
    ],
)
def test_misconfigured_authored_answer_specs_are_rejected_not_graded(spec):
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError) as excinfo:
        grade_exam_submission(exam, {"q1": spec}, {"q1": "12"})

    # A configuration failure is not a learner penalty result.
    assert not isinstance(excinfo.value, ExamScore)


def test_malformed_spec_is_rejected_even_when_the_response_is_missing():
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "not-a-number")},
            {},
        )


@pytest.mark.parametrize(
    "responses",
    [
        None,
        [("q1", "1")],
        "q1=1",
    ],
)
def test_responses_must_be_a_mapping(responses):
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="[Mm]apping"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "1")},
            responses,
        )


def test_non_string_item_ids_are_rejected_without_a_sorting_crash():
    exam = _exam(_auto_item("q1"))
    with pytest.raises(ExamSubmissionError, match="string"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "1")},
            {1: "1"},
        )

    with pytest.raises(ExamSubmissionError, match="string"):
        grade_exam_submission(
            exam,
            {"q1": AnswerSpec("integer", "1"), 1: AnswerSpec("integer", "2")},
            {"q1": "1"},
        )


# --- untrusted input bounds -------------------------------------------------

def test_oversized_response_never_reaches_the_verifier(monkeypatch):
    real_grade = exam_submission_module.grade_answer_spec
    seen: list[str] = []

    def spy(spec, raw):
        seen.append(raw)
        return real_grade(spec, raw)

    monkeypatch.setattr(exam_submission_module, "grade_answer_spec", spy)

    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    oversized = "1" * (MAX_RESPONSE_CHARS + 1)
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "1")},
        {"q1": oversized},
    )

    assert result.items[0].status == "unverified"
    assert oversized not in seen


def test_oversized_non_blank_response_is_unverified_not_penalised():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "1")},
        {"q1": "1" * (MAX_RESPONSE_CHARS + 1)},
    )

    assert result.items[0].status == "unverified"
    assert result.items[0].awarded_marks == Fraction(0)
    assert result.incorrect_count == 0
    assert result.unverified_marks == Fraction(2)


def test_oversized_whitespace_only_response_is_still_blank_and_unanswered():
    exam = _exam(_auto_item("q1", 2, MarkingRule.penalty(1)))
    result = grade_exam_submission(
        exam,
        {"q1": AnswerSpec("integer", "1")},
        {"q1": " " * (MAX_RESPONSE_CHARS + 100)},
    )

    assert result.items[0].status == "unanswered"
    assert result.items[0].awarded_marks == Fraction(0)
    assert result.unanswered_count == 1
