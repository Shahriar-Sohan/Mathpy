"""Original beginner mock definition catalog for the EXAM05 router.

This module is pure trusted configuration: it builds one always-available
counting practice paper and performs no database, file, network or learner
lookup. No skill is assumed to be unlocked; the paper covers ``sn.counting``
only.

The paper has three distinct original English prompts. Each prompt states its
whole scenario in text, so the paper is answerable without a picture, diagram
or other visual-only source. The three tasks vary the counting situation:

* counting on (a known group joined by more items);
* counting back (a known group with items removed);
* counting two groups together.

All quantities are small positive whole numbers and the arithmetic stays
within addition and subtraction; no multiplication or signed arithmetic is
required. Each item is worth exactly one mark under
:meth:`~mathmentor.exam_scoring.MarkingRule.full_credit`, so a wrong answer
scores zero and incurs no penalty.

The 300-second (five-minute) duration is a local practice budget, not an
official time allowance. The paper is partial-syllabus practice for counting
only; it is not an official paper and is not a measure of whole-course
readiness.

Public definition fields (title, prompts and syllabus disclosure) contain no
hint or answer key. Expected answers live only in the private ``answer_specs``
mapping, which :class:`~mathmentor.mock_routes.MockDefinition` validates with
the real EXAM02 definition check.
"""
from __future__ import annotations

from .contracts import AnswerSpec
from .exam_scoring import Exam, ExamItem, MarkingRule
from .mock_routes import (
    ORIGIN_ORIGINAL_PRACTICE,
    MockDefinition,
    MockPrompt,
)

__all__ = ["build_mock_catalog"]

DEFINITION_ID = "counting-starter-v1"
PROFILE_ID = "fieldnotes-foundations"
PROFILE_VERSION = 1
DURATION_SECONDS = 300

_SKILL_ID = "sn.counting"

# Item ids are descriptive so a result view names the counting situation
# rather than a bare question number.
_PROMPT_TEXT = {
    "count-on": (
        "Ana has 9 counters. Her friend gives her 4 more counters. "
        "How many counters does Ana have now?"
    ),
    "count-back": (
        "A shelf holds 18 books. A helper removes 6 books from the shelf. "
        "How many books are left on the shelf?"
    ),
    "two-groups": (
        "There are 8 paint pots in one cupboard and 7 paint pots in another "
        "cupboard. How many paint pots are there in the two cupboards "
        "altogether?"
    ),
}

# Private trusted keys. They are intentionally absent from every public
# prompt, title and disclosure above.
_ANSWER_VALUE = {
    "count-on": "13",
    "count-back": "12",
    "two-groups": "15",
}

_SYLLABUS_DISCLOSURE = (
    "Original local practice only. This is not an official paper. "
    "The 300-second (five-minute) duration is a local practice budget, not "
    "an official time allowance. The paper covers counting only, so it is "
    "partial-syllabus practice, not a full-syllabus paper, and it is not a "
    "measure of whole-course readiness."
)


def build_mock_catalog() -> dict[str, MockDefinition]:
    """Return a fresh registry with the single always-available mock.

    The returned mapping is keyed by ``counting-starter-v1`` and its only
    definition has the same ``definition_id``. Each call constructs fresh
    frozen definitions, so callers cannot mutate another caller's catalog.
    """
    prompts = {
        item_id: MockPrompt(text, ORIGIN_ORIGINAL_PRACTICE)
        for item_id, text in _PROMPT_TEXT.items()
    }
    exam = Exam(
        tuple(
            ExamItem(
                item_id=item_id,
                topic=_SKILL_ID,
                marks=1,
                rule=MarkingRule.full_credit(),
            )
            for item_id in _PROMPT_TEXT
        )
    )
    answer_specs = {
        item_id: AnswerSpec("integer", value)
        for item_id, value in _ANSWER_VALUE.items()
    }

    definition = MockDefinition(
        definition_id=DEFINITION_ID,
        title="Counting starter: local practice",
        profile_id=PROFILE_ID,
        profile_version=PROFILE_VERSION,
        duration_seconds=DURATION_SECONDS,
        exam=exam,
        answer_specs=answer_specs,
        prompts=prompts,
        partial_syllabus=True,
        syllabus_disclosure=_SYLLABUS_DISCLOSURE,
    )
    return {DEFINITION_ID: definition}
