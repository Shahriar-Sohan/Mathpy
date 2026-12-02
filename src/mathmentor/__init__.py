"""MathMentor — versioned curriculum graph and constrained grading engine.

Public facade for the learner engine. The FastAPI/SQLite layer (next
increment) imports these symbols and binds them to persistence.

Public contracts (see ``contracts.py`` for full documentation):

* ``CurriculumGraph`` — the validated, versioned graph.
* ``SkillNode`` — one skill entry (playable | pending).
* ``Question`` / ``CheckpointSpec`` — a question and its checkpoint.
* ``ExerciseSpec`` — a deterministic question-generation description.
* ``GradingResult`` — a structured, never-raising numeric grading outcome.
* ``CoverageReport`` — computed playable/pending coverage per strand.

Never ``eval``: data is parsed as JSON and strict numeric literals only.
"""
from .contracts import (
    AnswerSpec,
    CheckpointSpec,
    CurriculumGraph,
    CoverageReport,
    ExerciseSpec,
    GradingResult,
    Profile,
    Question,
    SkillNode,
    Strand,
    TopicSource,
)
from .content import attach_skill, build_prompt, generate_question, generate_variants
from .errors import ContentGenerationError, GraphValidationError
from .graph import load_graph, validate_graph_semantic, validate_graph_structural
from .grading import grade_answer_spec, grade_numeric, parse_numeric
from .manifest import coverage_report, default_graph_path, load_default_graph

__all__ = [
    "AnswerSpec",
    "CheckpointSpec",
    "CurriculumGraph",
    "CoverageReport",
    "ContentGenerationError",
    "ExerciseSpec",
    "GraphValidationError",
    "GradingResult",
    "Profile",
    "Question",
    "SkillNode",
    "Strand",
    "TopicSource",
    "attach_skill",
    "build_prompt",
    "coverage_report",
    "default_graph_path",
    "generate_question",
    "generate_variants",
    "grade_answer_spec",
    "grade_numeric",
    "load_default_graph",
    "load_graph",
    "parse_numeric",
    "validate_graph_semantic",
    "validate_graph_structural",
]
