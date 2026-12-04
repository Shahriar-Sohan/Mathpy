"""Public core contracts for the MathMentor learner engine.

These dataclasses are the stable, dependency-free facade the FastAPI/SQLite
layer (next increment) maps onto persistence. They are frozen, contain only
stdlib types, and are designed so that JSON (de)serialisation is a pure
mapping, never ``eval``.

Contract invariants documented here:

* Identifiers are kebab-case-ish strings (e.g. ``sn.counting``); no spaces.
* An exercise family is one of ``count_items`` or ``equal_groups``.
* A skill is either ``playable`` (has an exercise spec and a checkpoint) or
  ``pending`` (explicitly incomplete CBSE/syllabus coverage; carries no spec
  and no checkpoint).
* An answer is a *constrained* exact literal (``integer``, ``fraction``,
  ``expression``, or bounded ``matrix``), never arbitrary code.
* Grading is deterministic and exact: ``Fraction`` arithmetic for numeric
  and matrix answers, bounded symbolic comparison for expressions — no
  float, no ``eval``, no network.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Mapping, Optional, Tuple


# --- answer-intent contract ───────────────────────────────────────────────────
# The authored answer intent is an explicit, per-answer-spec control over
# which answer form is acceptable. None means "generic equivalence"
# (any equivalent form: factored, expanded, or regrouped). "expanded"
# means the answer must be fully expanded: a sum of monomial terms (rational
# coefficients, no unexpanded products or powers of sums). Only the
# symbolic_equivalence family authors the expanded intent today; numeric and
# generic-expression answers never carry it.
EXPANDED_INTENT = "expanded"
SUPPORTED_ANSWER_INTENTS = (EXPANDED_INTENT,)


# --- sub-contracts -----------------------------------------------------------

@dataclass(frozen=True)
class TopicSource:
    """Provenance for one skill outcome."""
    profile: str                 # e.g. "cbse-041-2026-27"
    year: int                    # e.g. 2026
    section: str                 # e.g. "Class XI - Unit I"
    page: Optional[str]          # e.g. "2"; may be None
    formative_only: bool         # True if assessed only formatively
    required: bool               # True if required, False if optional


@dataclass(frozen=True)
class Profile:
    """The curriculum profile (a reference syllabus) the graph is built on."""
    id: str
    name: str
    board: str
    year: int
    source_url: str


@dataclass(frozen=True)
class ExerciseSpec:
    """Deterministic question-generation description.

    For ``count_items`` the ``min_value``/``max_value`` bounds are the item
    count. For ``equal_groups`` they bound the per-group count and
    ``min_groups``/``max_groups`` (present only for ``equal_groups``) bound the
    number of groups. For ``symbolic_equivalence`` they bound the polynomial
    degree of the generated target expression; no group bounds are carried.
    """
    family: str
    context: str
    min_value: int
    max_value: int
    min_groups: Optional[int] = None
    max_groups: Optional[int] = None


@dataclass(frozen=True)
class Strand:
    id: str
    name: str


@dataclass(frozen=True)
class SkillNode:
    """A single skill in the curriculum graph."""
    id: str
    title: str
    strand: str
    prerequisites: Tuple[str, ...]
    status: str  # "playable" | "pending"
    exercise_spec: Optional[ExerciseSpec]
    source: Optional[TopicSource]


@dataclass(frozen=True)
class AnswerSpec:
    """Constrained exact answer key.

    ``kind`` is one of "integer" | "fraction" (a strict numeric literal:
    digits, digits.digits, or digits/digits), "expression" (a one-variable
    rational polynomial literal over ``x``, validated by the bounded exact
    symbolic engine), or "matrix" (a bounded exact matrix literal of 1..3
    rows and columns with exact rational cells; the shared grader compares
    cells in their original row and column positions). The "matrix" kind is
    accepted by :func:`mathmentor.grading.grade_answer_spec`; curriculum
    graph authoring does not accept it yet.

    ``intent`` is an optional, explicit answer-form intent. ``None`` is the
    generic equivalence contract (any equivalent form). ``"expanded"`` is
    the authored prompt-scoped intent: the answer must be fully expanded
    (a sum of monomial terms). Only "expression" answers carry an intent;
    constructing any other kind with an intent raises ``ValueError``.
    """
    kind: str   # "integer" | "fraction" | "expression" | "matrix"
    value: str  # strict literal for the kind: numeric, expression, or matrix literal
    intent: Optional[str] = None  # None | EXPANDED_INTENT

    def __post_init__(self):
        if self.intent is not None and self.intent not in SUPPORTED_ANSWER_INTENTS:
            raise ValueError(
                f"unsupported answer intent {self.intent!r}; expected one of {SUPPORTED_ANSWER_INTENTS}"
            )
        if self.intent is not None and self.kind != "expression":
            raise ValueError("intent is only defined for expression answers")


@dataclass(frozen=True)
class Question:
    """One independently-graded question."""
    id: str
    skill_id: str
    kind: str
    prompt: str
    answer: AnswerSpec
    seed: Optional[int] = None


@dataclass(frozen=True)
class CheckpointSpec:
    """A graded checkpoint over a skill's questions."""
    id: str
    skill_id: str
    question_ids: Tuple[str, ...]
    min_correct: int
    total: int


# --- aggregate contracts -----------------------------------------------------

@dataclass(frozen=True)
class CurriculumGraph:
    """The validated, versioned curriculum graph.

    ``skills`` and ``questions`` are plain read-only dicts keyed by id; the
    contract does not deep-freeze the values beyond the frozen dataclasses
    themselves. Treat as read-only — never mutate.
    """
    version: int
    profile: Profile
    strands: Tuple[Strand, ...]
    skills: Mapping[str, SkillNode]
    questions: Mapping[str, Question]
    checkpoints: Mapping[str, CheckpointSpec]
    source_url: str = ""


@dataclass(frozen=True)
class GradingResult:
    """Structured, deterministic grading output for a numeric answer."""
    correct: bool
    parsed: Optional[Fraction]
    expected: Fraction
    message: str


@dataclass(frozen=True)
class ExpressionResult:
    """Structured, deterministic grading output for an expression answer.

    ``parsed`` is the answer literal only when the comparison completed
    (equivalent/wrong); ``None`` when the answer could not be parsed or the
    comparison was unsupported. ``status`` is "equivalent" | "wrong" |
    "unsupported" and ``correct`` mirrors it (True only for equivalent).
    """
    correct: bool
    status: str                    # "equivalent" | "wrong" | "unsupported"
    parsed: Optional[str]
    expected: str
    message: str
    expected_exclusions: tuple = ()
    answer_exclusions: tuple = ()


@dataclass(frozen=True)
class CoverageReport:
    """Computed summary separating playable and pending coverage."""
    total_skills: int
    playable_skills: int
    pending_skills: int
    playable_skill_ids: frozenset
    pending_skill_ids: frozenset
    formative_only_pending_skill_ids: frozenset
    strands: Tuple[Mapping[str, Any], ...]


__all__ = [
    "TopicSource",
    "Profile",
    "ExerciseSpec",
    "Strand",
    "SkillNode",
    "AnswerSpec",
    "Question",
    "CheckpointSpec",
    "CurriculumGraph",
    "GradingResult",
    "ExpressionResult",
    "CoverageReport",
]
