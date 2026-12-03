"""Raw mock-exam responses -> trusted outcomes -> exact exam score (EXAM02).

This is a pure adapter between untrusted learner text and the two existing
authorities:

* :func:`mathmentor.grading.grade_answer_spec` verifies one raw answer against
  its trusted :class:`~mathmentor.contracts.AnswerSpec`;
* :func:`mathmentor.exam_scoring.score_exam` applies the exam's authored
  marking rules to already-classified :class:`~mathmentor.exam_scoring.ItemOutcome`
  values and produces the existing :class:`~mathmentor.exam_scoring.ExamScore`.

The adapter never re-implements verification, marking arithmetic, rubric
awards or aggregation.

Classification
--------------
* A missing response key, a blank/whitespace-only string, or a blank manual
  response is ``unanswered`` (always zero).
* An auto-gradeable item (a non-rubric item) needs exactly one trusted
  ``AnswerSpec``. A parseable numeric answer that matches, or a supported
  expression that is equivalent, is ``verified``.
* A parseable numeric mismatch, or a supported expression that is genuinely
  different (including a different domain/exclusion set), is ``incorrect``.
* A non-blank answer the verifier cannot parse or honestly compare is
  ``unverified``; the scorer never penalises that status.
* A rubric item is manual. A non-blank response stays ``unverified`` — this
  adapter never invents rubric awards or client-supplied partial marks. A
  blank rubric response is ``unanswered``.

Safety
------
* Response ids and answer-spec ids must all be known exam items; every
  auto-gradeable item must have exactly one answer spec; manual rubric items
  must not have one.
* Response values must be raw strings. Structured statuses/marks supplied by
  a client are rejected rather than trusted.
* Raw non-blank responses are stripped and capped at ``MAX_RESPONSE_CHARS``
  before the verifier is invoked; an over-long non-blank answer is treated as
  ``unverified`` (never penalised), while whitespace-only input is still
  ``unanswered``.
* Trusted answer keys are validated through the real verifier before any
  response is graded. A malformed/misconfigured key raises
  :class:`ExamSubmissionError`; it is never converted into a learner
  ``incorrect`` outcome or a penalty. :func:`validate_exam_definition`
  exposes the same exam/key check without responses so a caller can refuse
  to begin work on an ungradeable exam.
* The returned object is the existing ``ExamScore``: it contains item/topic
  aggregates only, never answer keys or verifier messages.
"""
from __future__ import annotations

from collections.abc import Mapping

from .contracts import AnswerSpec, ExpressionResult, GradingResult
from .exam_scoring import (
    Exam,
    ExamScoringError,
    ExamScore,
    ItemOutcome,
    score_exam,
)
from .grading import grade_answer_spec

__all__ = [
    "ExamSubmissionError",
    "MAX_RESPONSE_CHARS",
    "grade_exam_submission",
    "validate_exam_definition",
]

# Raw learner answers are untrusted. This bound is applied before the
# verifier sees them; the verifier has its own stricter numeric/expression
# bounds. Over-long non-blank answers are unverified, never penalised.
MAX_RESPONSE_CHARS = 512


class ExamSubmissionError(ExamScoringError):
    """The submission or its trusted answer keys are invalid."""


def _require_mapping(value: object, what: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ExamSubmissionError(f"{what} must be a mapping")
    return value


def _require_string_keys(mapping: Mapping, what: str) -> None:
    for item_id in mapping:
        if not isinstance(item_id, str) or not item_id.strip():
            raise ExamSubmissionError(
                f"{what} item ids must be non-empty strings"
            )


def _validate_submission_keys(
    exam: Exam,
    answer_specs: Mapping,
    responses: Mapping,
) -> tuple[set[str], set[str]]:
    """Validate id sets and return (auto item ids, manual item ids)."""
    exam_ids = {item.item_id for item in exam.items}
    auto_ids = {
        item.item_id for item in exam.items if item.rule.kind != "rubric"
    }
    manual_ids = exam_ids - auto_ids

    response_ids = set(responses)
    spec_ids = set(answer_specs)

    problems: list[str] = []
    unknown_responses = sorted(response_ids - exam_ids)
    if unknown_responses:
        problems.append(f"unknown response item id(s): {unknown_responses!r}")
    unknown_specs = sorted(spec_ids - exam_ids)
    if unknown_specs:
        problems.append(f"unknown answer spec item id(s): {unknown_specs!r}")
    missing_specs = sorted(auto_ids - spec_ids)
    if missing_specs:
        problems.append(
            f"missing answer spec for auto-gradeable item id(s): {missing_specs!r}"
        )
    manual_specs = sorted(manual_ids & spec_ids)
    if manual_specs:
        problems.append(
            f"answer spec supplied for manual rubric item id(s): {manual_specs!r}"
        )
    if problems:
        raise ExamSubmissionError("; ".join(problems))

    return auto_ids, manual_ids


def _validate_answer_spec(item_id: str, spec: object) -> AnswerSpec:
    """Validate one trusted key with the real verifier, without a learner.

    A key must parse and grade against itself. This rejects an unsupported
    kind, an unparseable expected literal, an empty expected expression, a
    non-string value, and an expanded-intent key that is not structurally
    expanded — before any learner response is classified.
    """
    if not isinstance(spec, AnswerSpec):
        raise ExamSubmissionError(
            f"invalid authored answer spec for item {item_id!r}: "
            "expected AnswerSpec"
        )
    if not isinstance(spec.value, str) or not spec.value.strip():
        raise ExamSubmissionError(
            f"invalid authored answer spec for item {item_id!r}: "
            "value must be a non-empty string"
        )

    try:
        check = grade_answer_spec(spec, spec.value)
    except ValueError as exc:
        raise ExamSubmissionError(
            f"invalid authored answer spec for item {item_id!r}"
        ) from exc

    if isinstance(check, GradingResult):
        valid = check.correct and check.parsed is not None
    elif isinstance(check, ExpressionResult):
        valid = check.correct and check.status == "equivalent"
    else:  # defensive: the shared dispatch must return a known result type
        valid = False
    if not valid:
        raise ExamSubmissionError(
            f"invalid authored answer spec for item {item_id!r}: "
            "the trusted answer is not gradeable"
        )
    return spec


def _validate_trusted_definition(
    exam: Exam,
    answer_specs: object,
    responses: Mapping,
) -> tuple[set[str], set[str]]:
    """Validate the trusted exam/key snapshot and return (auto, manual) ids.

    Shared by :func:`validate_exam_definition` (no responses) and
    :func:`grade_exam_submission` so there is exactly one definition check.
    """
    answer_specs = _require_mapping(answer_specs, "answer_specs")
    _require_string_keys(answer_specs, "answer_specs")

    auto_ids, manual_ids = _validate_submission_keys(
        exam, answer_specs, responses
    )

    # Validate every trusted key before looking at any learner value, so a
    # bad key is rejected even when its item was left unanswered.
    for item in exam.items:
        if item.item_id in auto_ids:
            _validate_answer_spec(item.item_id, answer_specs[item.item_id])

    return auto_ids, manual_ids


def validate_exam_definition(
    exam: Exam,
    answer_specs: Mapping[str, AnswerSpec],
) -> None:
    """Validate an exam and its trusted private answer keys alone.

    This is the definition-only half of :func:`grade_exam_submission`: the
    same id-set checks and the same real-verifier key validation, with no
    learner responses involved. A caller that must not begin work on an
    ungradeable exam (a timed sitting) calls this first; it never grades a
    dummy response and never creates an :class:`ExamScore`.

    Raises:
        ExamSubmissionError: if the exam or any trusted key is invalid,
            including a missing key for an auto-gradeable item, an unknown
            key, a key for a manual rubric item, or a malformed key.
    """
    if not isinstance(exam, Exam):
        raise ExamSubmissionError("exam must be an Exam")
    _validate_trusted_definition(exam, answer_specs, {})


def _classify(item_id: str, spec: AnswerSpec, text: str) -> str:
    """Map one non-blank, bounded raw answer to an outcome status."""
    try:
        result = grade_answer_spec(spec, text)
    except ValueError as exc:
        # The pre-flight self-check should have caught this. Keep the
        # guarantee anyway: a bad key is a configuration error, never a
        # learner penalty.
        raise ExamSubmissionError(
            f"invalid authored answer spec for item {item_id!r}"
        ) from exc

    if isinstance(result, GradingResult):
        if result.parsed is None:
            return "unverified"
        return "verified" if result.correct else "incorrect"

    if isinstance(result, ExpressionResult):
        if result.status == "equivalent":
            return "verified"
        if result.status == "wrong":
            return "incorrect"
        if result.status == "unsupported":
            return "unverified"

    raise ExamSubmissionError(
        f"verifier returned an unexpected result for item {item_id!r}"
    )


def grade_exam_submission(
    exam: Exam,
    answer_specs: Mapping[str, AnswerSpec],
    responses: Mapping[str, str],
) -> ExamScore:
    """Grade raw responses for ``exam`` and return its exact ``ExamScore``.

    ``answer_specs`` holds the trusted private keys for every auto-gradeable
    (non-rubric) item. ``responses`` maps exam item ids to raw learner text;
    absent ids are unanswered. Both mappings are fully validated before any
    response is graded.

    Raises:
        ExamSubmissionError: if the exam/mapping/ids/keys are invalid, or a
            response value is not a raw string.
    """
    if not isinstance(exam, Exam):
        raise ExamSubmissionError("exam must be an Exam")

    responses = _require_mapping(responses, "responses")
    _require_string_keys(responses, "responses")

    # One definition check, shared with callers that must validate a sitting
    # before it starts. Every trusted key is checked before any learner
    # value is looked at, so a bad key is rejected even when unanswered.
    auto_ids, manual_ids = _validate_trusted_definition(
        exam, answer_specs, responses
    )

    # Reject client-supplied structured statuses/marks wholesale before any
    # scoring can happen.
    for item_id, raw in responses.items():
        if not isinstance(raw, str):
            raise ExamSubmissionError(
                f"response for item {item_id!r} must be a raw string"
            )

    outcomes: list[ItemOutcome] = []
    for item in exam.items:
        raw = responses.get(item.item_id)
        if raw is None:
            outcomes.append(ItemOutcome(item.item_id, "unanswered"))
            continue

        text = raw.strip()
        if not text:
            outcomes.append(ItemOutcome(item.item_id, "unanswered"))
            continue

        if len(text) > MAX_RESPONSE_CHARS:
            outcomes.append(ItemOutcome(item.item_id, "unverified"))
            continue

        if item.item_id in manual_ids:
            # Manual rubric item: never fabricate an award. Non-blank work is
            # explicitly left pending as unverified.
            outcomes.append(ItemOutcome(item.item_id, "unverified"))
            continue

        status = _classify(item.item_id, answer_specs[item.item_id], text)
        outcomes.append(ItemOutcome(item.item_id, status))

    return score_exam(exam, outcomes)
