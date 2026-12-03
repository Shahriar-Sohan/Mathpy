"""TDD tests for the EXAM06 original beginner mock catalog.

Contract under test:
* :func:`mathmentor.mock_catalog.build_mock_catalog` returns one registry
  entry keyed ``counting-starter-v1`` whose definition id matches the key,
  for profile ``fieldnotes-foundations`` version 1;
* the single definition is always available, covers only ``sn.counting``
  (no locked-skill assumptions), and has three distinct original English
  prompts that are answerable from plain text alone;
* every item is worth one mark under a full-credit (no-penalty) rule, the
  duration is an explicit 300-second local practice budget, the paper is
  partial-syllabus and its disclosure says it is not an official paper and
  not a measure of whole-course readiness;
* public fields carry no hint or answer key; the private expected answers
  live in ``answer_specs`` and are accepted by the real grader;
* the real EXAM02 scoring adapter gives the exact expected totals for all
  correct, one wrong and blank responses;
* the real EXAM05 router can run the catalog definition end to end over an
  in-memory synthetic archive (no learner database or shared artifact).
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mathmentor.contracts import AnswerSpec
from mathmentor.exam_scoring import ExamScore
from mathmentor.exam_submission import grade_exam_submission
from mathmentor.grading import GradingResult, grade_answer_spec
from mathmentor.mock_catalog import build_mock_catalog
from mathmentor.mock_routes import (
    ORIGIN_ORIGINAL_PRACTICE,
    MockDefinition,
    MockPrompt,
    create_mock_router,
)

DEFINITION_ID = "counting-starter-v1"
PROFILE_ID = "fieldnotes-foundations"
PROFILE_VERSION = 1
DURATION_SECONDS = 300
SKILL_ID = "sn.counting"

ITEM_IDS = ("count-on", "count-back", "two-groups")
SCENARIO_NUMBERS = {
    "count-on": ("9", "4"),
    "count-back": ("18", "6"),
    "two-groups": ("8", "7"),
}

_START = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)
_VISUAL_ONLY_WORDS = {
    "chart",
    "color",
    "colour",
    "diagram",
    "drawing",
    "figure",
    "graph",
    "illustration",
    "image",
    "look",
    "looks",
    "photo",
    "picture",
    "pictured",
    "shown",
    "shaded",
}


def _definition() -> MockDefinition:
    return build_mock_catalog()[DEFINITION_ID]


def _expected_answers() -> dict[str, int]:
    """Derive the numeric results independently from the prompt scenarios.

    count-on: 9 counters plus 4 more
    count-back: 18 books with 6 removed
    two-groups: 8 paint pots plus 7 paint pots
    """
    return {
        "count-on": 9 + 4,
        "count-back": 18 - 6,
        "two-groups": 8 + 7,
    }


def _correct_responses() -> dict[str, str]:
    return {
        item_id: str(value) for item_id, value in _expected_answers().items()
    }


# --- catalog and public contract -------------------------------------------


def test_catalog_has_exactly_the_one_required_definition():
    catalog = build_mock_catalog()

    assert isinstance(catalog, dict)
    assert list(catalog) == [DEFINITION_ID]

    definition = catalog[DEFINITION_ID]
    assert isinstance(definition, MockDefinition)
    assert definition.definition_id == DEFINITION_ID
    assert definition.profile_id == PROFILE_ID
    assert definition.profile_version == PROFILE_VERSION
    assert definition.duration_seconds == DURATION_SECONDS
    assert definition.partial_syllabus is True


def test_disclosure_is_explicit_that_this_is_not_official_or_a_whole_course_measure():
    disclosure = _definition().syllabus_disclosure
    lowered = disclosure.lower()

    assert "300-second" in lowered
    assert "local practice budget" in lowered
    assert "not an official paper" in lowered
    assert "partial-syllabus" in lowered
    assert "not a full-syllabus paper" in lowered
    assert "not a measure of whole-course readiness" in lowered


def test_exam_has_three_one_mark_no_penalty_counting_items():
    definition = _definition()

    assert [item.item_id for item in definition.exam.items] == list(ITEM_IDS)
    assert set(definition.prompts) == set(ITEM_IDS)
    assert set(definition.answer_specs) == set(ITEM_IDS)

    for item in definition.exam.items:
        assert item.topic == SKILL_ID
        assert item.marks == Fraction(1)
        assert item.rule.kind == "full_credit"
        assert item.rule.penalty_marks == Fraction(0)


def test_prompts_are_three_distinct_original_accessible_english_texts():
    definition = _definition()

    texts = [definition.prompts[item_id].text for item_id in ITEM_IDS]
    assert len(texts) == 3
    assert len(set(texts)) == 3

    for item_id, text in zip(ITEM_IDS, texts):
        prompt = definition.prompts[item_id]
        assert isinstance(prompt, MockPrompt)
        assert prompt.origin == ORIGIN_ORIGINAL_PRACTICE
        assert prompt.source == ""
        assert text.isascii()
        assert text.strip() == text
        assert "?" in text
        assert re.search(r"[A-Za-z]", text) is not None

        words = set(re.findall(r"[a-z]+", text.lower()))
        assert words.isdisjoint(_VISUAL_ONLY_WORDS)

        # The prompt must state the scenario's starting quantities; the
        # answer is derived independently in this test module.
        for number in SCENARIO_NUMBERS[item_id]:
            assert number in text


def test_public_fields_do_not_contain_answers_or_hints():
    definition = _definition()
    expected = _expected_answers()

    public_prose = " ".join(
        [definition.title, definition.syllabus_disclosure]
        + [
            definition.prompts[item_id].text
            for item_id in ITEM_IDS
        ]
    )
    for article in ("hint", "answer key", "worked solution"):
        assert article not in public_prose.lower()

    for item_id, answer in expected.items():
        assert str(answer) not in definition.prompts[item_id].text
    for answer in expected.values():
        # No expected result may appear anywhere in public prose, not even
        # as an incidentally reused quantity from another prompt.
        assert str(answer) not in public_prose
        assert str(answer) not in definition.title
        assert str(answer) not in definition.syllabus_disclosure


def test_private_answers_are_real_gradeable_answer_specs():
    definition = _definition()
    expected = _expected_answers()

    for item_id, answer in expected.items():
        spec = definition.answer_specs[item_id]
        assert isinstance(spec, AnswerSpec)
        assert spec.kind == "integer"
        assert spec.intent is None

        result = grade_answer_spec(spec, str(answer))
        assert isinstance(result, GradingResult)
        assert result.correct is True
        assert result.parsed == Fraction(answer)


# --- exact scoring through the real EXAM02 adapter -------------------------


def test_all_correct_answers_score_exactly_three_of_three():
    definition = _definition()

    result = grade_exam_submission(
        definition.exam, definition.answer_specs, _correct_responses()
    )

    assert isinstance(result, ExamScore)
    assert result.available_marks == Fraction(3)
    assert result.awarded_marks == Fraction(3)
    assert result.item_count == 3
    assert result.verified_count == 3
    assert result.incorrect_count == 0
    assert result.unanswered_count == 0

    assert [score.item_id for score in result.items] == list(ITEM_IDS)
    assert [score.status for score in result.items] == ["verified"] * 3
    assert [score.awarded_marks for score in result.items] == [Fraction(1)] * 3

    assert [topic.topic for topic in result.topics] == [SKILL_ID]
    assert result.topics[0].available_marks == Fraction(3)
    assert result.topics[0].awarded_marks == Fraction(3)
    assert result.topics[0].verified_count == 3


def test_one_wrong_answer_scores_exactly_two_of_three_with_no_penalty():
    definition = _definition()
    responses = _correct_responses()
    wrong_item = "count-back"
    responses[wrong_item] = str(_expected_answers()[wrong_item] + 1)

    result = grade_exam_submission(
        definition.exam, definition.answer_specs, responses
    )

    by_id = {score.item_id: score for score in result.items}
    assert result.available_marks == Fraction(3)
    assert result.awarded_marks == Fraction(2)
    assert result.verified_count == 2
    assert result.incorrect_count == 1
    assert result.unanswered_count == 0
    assert by_id[wrong_item].status == "incorrect"
    assert by_id[wrong_item].awarded_marks == Fraction(0)
    assert all(
        score.awarded_marks == Fraction(1)
        for item_id, score in by_id.items()
        if item_id != wrong_item
    )


@pytest.mark.parametrize(
    "responses",
    [
        {},
        {item_id: "" for item_id in ITEM_IDS},
        {item_id: " \t\n " for item_id in ITEM_IDS},
    ],
    ids=["missing", "empty-strings", "whitespace-only"],
)
def test_blank_answers_score_exactly_zero(responses):
    definition = _definition()

    result = grade_exam_submission(
        definition.exam, definition.answer_specs, responses
    )

    assert result.available_marks == Fraction(3)
    assert result.awarded_marks == Fraction(0)
    assert result.verified_count == 0
    assert result.incorrect_count == 0
    assert result.unanswered_count == 3
    assert all(score.status == "unanswered" for score in result.items)
    assert all(score.awarded_marks == Fraction(0) for score in result.items)


# --- real isolated EXAM05 router -------------------------------------------


def test_catalog_definition_runs_through_the_real_isolated_router():
    definition = _definition()
    connection = sqlite3.connect(":memory:", check_same_thread=False)

    @contextmanager
    def connect():
        # One synthetic in-memory database for this test only; the router
        # closes nothing because this is a caller-owned context manager.
        # FastAPI's TestClient may service requests on worker threads, so
        # this test-local connection opts out of sqlite3's thread affinity.
        yield connection

    try:
        router = create_mock_router(
            {DEFINITION_ID: definition},
            lambda: _START,
            connect,
        )
        app = FastAPI()
        app.include_router(router, prefix="/api/mock")

        with TestClient(app) as client:
            started = client.post(
                "/api/mock/sessions", json={"definition_id": DEFINITION_ID}
            )
            assert started.status_code == 201, started.text
            active = started.json()

            assert active["status"] == "active"
            assert active["definition_id"] == DEFINITION_ID
            assert active["definition"] == {
                "id": DEFINITION_ID,
                "title": definition.title,
                "profile": {"id": PROFILE_ID, "version": PROFILE_VERSION},
                "duration_seconds": DURATION_SECONDS,
                "partial_syllabus": True,
                "syllabus_disclosure": definition.syllabus_disclosure,
            }
            assert active["hints"] == "off"
            assert [item["item_id"] for item in active["items"]] == list(
                ITEM_IDS
            )
            assert [
                item["prompt"] for item in active["items"]
            ] == [
                definition.prompts[item_id].text for item_id in ITEM_IDS
            ]
            assert all(
                item["origin"] == ORIGIN_ORIGINAL_PRACTICE
                and item["source"] is None
                and item["marks"] == "1"
                and item["rule"] == {"kind": "full_credit"}
                for item in active["items"]
            )

            pre_finish = started.text
            for private_field in (
                '"answer_specs"',
                '"expected"',
                '"correct"',
                '"score"',
                '"verdict"',
            ):
                assert private_field not in pre_finish

            session_id = active["session_id"]
            for item_id, answer in _expected_answers().items():
                saved = client.put(
                    f"/api/mock/sessions/{session_id}/answers/{item_id}",
                    json={"text": str(answer)},
                )
                assert saved.status_code == 200, saved.text

            finished = client.post(
                f"/api/mock/sessions/{session_id}/finish"
            )
            assert finished.status_code == 200, finished.text
            score = finished.json()["score"]

            assert score["available_marks"] == "3"
            assert score["awarded_marks"] == "3"
            assert score["item_count"] == 3
            assert score["verified_count"] == 3
            assert score["incorrect_count"] == 0
            assert score["unanswered_count"] == 0
            assert [item["status"] for item in score["items"]] == [
                "verified"
            ] * 3
            assert all(
                item["topic"] == SKILL_ID for item in score["items"]
            )
    finally:
        connection.close()
