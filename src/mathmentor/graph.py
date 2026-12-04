"""Versioned curriculum graph: loader + validator.

This is the core contract enforced by tests. A graph is only as useful as its
rejections, so everything below is deliberately strict and explicit.

* ``validate_graph_structural`` checks shape — required keys, types, enum
  values, spec/answer-kind whitelists. Raises ``GraphValidationError``.
* ``validate_graph_semantic`` checks the graph as a *graph* — duplicate ids,
  dangling references, cycles, checkpoint/question alignment.
* ``load_graph`` combines both and materialises frozen contract objects.

Nothing here ever ``eval``s anything. Data is parsed as JSON; numeric answers
are parsed through the strict numeric grammar in ``mathmentor.grading``, and
matrix answers through the bounded exact parser in ``mathmentor.matrix_literal``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping, TypeVar

from .contracts import (
    SUPPORTED_ANSWER_INTENTS,
    AnswerSpec,
    CheckpointSpec,
    CurriculumGraph,
    ExerciseSpec,
    Profile,
    Question,
    SkillNode,
    Strand,
    TopicSource,
)
from .content import ANSWER_INTENT_FOR_FAMILY, SUPPORTED_FAMILIES
from .errors import GraphValidationError
from .fraction_parts import MAX_DENOMINATOR, MIN_DENOMINATOR
from .matrix_entry import MAX_DIMENSION, MIN_DIMENSION
from .matrix_literal import parse_matrix_literal
from .matrix_transpose import (
    MAX_DIMENSION as MATRIX_TRANSPOSE_MAX_DIMENSION,
    MIN_DIMENSION as MATRIX_TRANSPOSE_MIN_DIMENSION,
)
from .place_value import MAX_DIGITS, MIN_DIGITS
from .grading import parse_numeric

QUESTION_KINDS = (
    "count_items",
    "equal_groups",
    "symbolic_equivalence",
    "determinant_2x2",
    "fraction_parts",
    "place_value",
    "signed_number_order",
    "decimal_place_value",
    "matrix_entry",
    "matrix_transpose",
)
ANSWER_KINDS = ("integer", "fraction", "expression", "matrix")
SKILL_STATUSES = ("playable", "pending")

T = TypeVar("T")


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise GraphValidationError(message)


def _require_str(value: Any, field: str) -> str:
    _require(
        isinstance(value, str) and value.strip() != "",
        f"{field} must be a non-empty string",
    )
    return value


def _require_int(value: Any, field: str) -> int:
    _require(isinstance(value, int) and not isinstance(value, bool), f"{field} must be an integer")
    return value


def _require_str_list(value: Any, field: str) -> list[str]:
    _require(isinstance(value, list), f"{field} must be a list")
    for i, item in enumerate(value):
        _require(isinstance(item, str) and item.strip() != "", f"{field}[{i}] must be a non-empty string")
    return value


def _validate_source(value: Any, field: str) -> TopicSource | None:
    if value is None:
        return None
    _require(isinstance(value, dict), f"{field} must be an object or null")
    for k in ("profile", "section"):
        _require_str(value.get(k), f"{field}.{k}")
    year = _require_int(value.get("year"), f"{field}.year")
    formative_only = value.get("formative_only")
    _require(isinstance(formative_only, bool), f"{field}.formative_only must be a boolean")
    required = value.get("required")
    _require(isinstance(required, bool), f"{field}.required must be a boolean")
    page = value.get("page")
    _require(page is None or isinstance(page, str), f"{field}.page must be a string or null")
    return TopicSource(
        profile=value["profile"],
        year=year,
        section=value["section"],
        page=page,
        formative_only=formative_only,
        required=required,
    )


def _validate_exercise_spec(value: Any, field: str) -> ExerciseSpec | None:
    if value is None:
        return None
    _require(isinstance(value, dict), f"{field} must be an object or null")
    family = value.get("family")
    _require(isinstance(family, str) and family in SUPPORTED_FAMILIES,
             f"{field}.family must be one of {SUPPORTED_FAMILIES}")
    context = _require_str(value.get("context"), f"{field}.context")
    min_value = _require_int(value.get("min_value"), f"{field}.min_value")
    max_value = _require_int(value.get("max_value"), f"{field}.max_value")
    _require(min_value >= 1, f"{field}.min_value must be >= 1")
    _require(max_value >= min_value,
             f"{field}.max_value must be >= min_value")
    min_groups = value.get("min_groups")
    max_groups = value.get("max_groups")
    if family == "symbolic_equivalence":
        _require(min_value >= 2, f"{field}.min_value (degree) must be >= 2")
        _require(max_value <= 3, f"{field}.max_value (degree) must be <= 3")
        _require(min_groups is None and max_groups is None,
                 f"{field} must not carry min_groups/max_groups for family symbolic_equivalence")
        min_groups = None
        max_groups = None
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "determinant_2x2":
        _require(min_value >= 1, f"{field}.min_value (entry) must be >= 1")
        _require(max_value <= 9, f"{field}.max_value (entry) must be <= 9")
        _require(min_groups is None and max_groups is None,
                 f"{field} must not carry min_groups/max_groups for family determinant_2x2")
        min_groups = None
        max_groups = None
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "fraction_parts":
        _require(
            min_value >= MIN_DENOMINATOR,
            f"{field}.min_value (denominator) must be >= {MIN_DENOMINATOR}",
        )
        _require(
            max_value <= MAX_DENOMINATOR,
            f"{field}.max_value (denominator) must be <= {MAX_DENOMINATOR}",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family fraction_parts",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "place_value":
        _require(
            min_value >= MIN_DIGITS,
            f"{field}.min_value (digit) must be >= {MIN_DIGITS}",
        )
        _require(
            max_value <= MAX_DIGITS,
            f"{field}.max_value (digit) must be <= {MAX_DIGITS}",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family place_value",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "signed_number_order":
        # The declared magnitude envelope is fixed: exactly 1..20.
        _require(
            min_value == 1,
            f"{field}.min_value (magnitude) must be 1",
        )
        _require(
            max_value == 20,
            f"{field}.max_value (magnitude) must be 20",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family signed_number_order",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "decimal_place_value":
        # The declared denominator envelope is fixed: exactly 10..100.
        _require(
            min_value == 10,
            f"{field}.min_value (denominator) must be 10",
        )
        _require(
            max_value == 100,
            f"{field}.max_value (denominator) must be 100",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family decimal_place_value",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "matrix_entry":
        # The declared dimension envelope is fixed: exactly 2..3.
        _require(
            min_value == MIN_DIMENSION,
            f"{field}.min_value (dimension) must be {MIN_DIMENSION}",
        )
        _require(
            max_value == MAX_DIMENSION,
            f"{field}.max_value (dimension) must be {MAX_DIMENSION}",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family matrix_entry",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "matrix_transpose":
        # The declared dimension envelope is fixed: exactly 2..3.
        _require(
            min_value == MATRIX_TRANSPOSE_MIN_DIMENSION,
            f"{field}.min_value (dimension) must be {MATRIX_TRANSPOSE_MIN_DIMENSION}",
        )
        _require(
            max_value == MATRIX_TRANSPOSE_MAX_DIMENSION,
            f"{field}.max_value (dimension) must be {MATRIX_TRANSPOSE_MAX_DIMENSION}",
        )
        _require(
            min_groups is None and max_groups is None,
            f"{field} must not carry min_groups/max_groups for family matrix_transpose",
        )
        return ExerciseSpec(
            family=family,
            context=context,
            min_value=min_value,
            max_value=max_value,
            min_groups=None,
            max_groups=None,
        )
    if family == "equal_groups":
        min_groups = _require_int(min_groups, f"{field}.min_groups")
        max_groups = _require_int(max_groups, f"{field}.max_groups")
        _require(min_groups >= 2, f"{field}.min_groups must be >= 2")
        _require(max_groups >= min_groups, f"{field}.max_groups must be >= min_groups")
    else:
        _require(min_groups is None and max_groups is None,
                 f"{field} must not carry min_groups/max_groups for family {family}")
        min_groups = None
        max_groups = None
    return ExerciseSpec(
        family=family,
        context=context,
        min_value=min_value,
        max_value=max_value,
        min_groups=min_groups,
        max_groups=max_groups,
    )


def _validate_profile(value: Any) -> Profile:
    _require(isinstance(value, dict), "profile must be an object")
    return Profile(
        id=_require_str(value.get("id"), "profile.id"),
        name=_require_str(value.get("name"), "profile.name"),
        board=_require_str(value.get("board"), "profile.board"),
        year=_require_int(value.get("year"), "profile.year"),
        source_url=_require_str(value.get("source_url"), "profile.source_url"),
    )


def _validate_skill(value: Any, index: int) -> SkillNode:
    field = f"skills[{index}]"
    _require(isinstance(value, dict), f"{field} must be an object")
    skill_id = _require_str(value.get("id"), f"{field}.id")
    title = _require_str(value.get("title"), f"{field}.title")
    strand = _require_str(value.get("strand"), f"{field}.strand")
    prerequisites = _require_str_list(value.get("prerequisites", []), f"{field}.prerequisites")
    status = value.get("status")
    _require(status in SKILL_STATUSES,
             f"{field}.status must be one of {SKILL_STATUSES}, got {status!r}")
    exercise_spec = _validate_exercise_spec(value.get("exercise_spec"), f"{field}.exercise_spec")
    source = _validate_source(value.get("source"), f"{field}.source")
    if status == "pending" and exercise_spec is not None:
        raise GraphValidationError(
            f"{field}: pending skill {skill_id!r} must not carry an exercise_spec"
        )
    if status == "playable" and exercise_spec is None:
        raise GraphValidationError(
            f"{field}: playable skill {skill_id!r} must carry an exercise_spec"
        )
    return SkillNode(
        id=skill_id,
        title=title,
        strand=strand,
        prerequisites=tuple(prerequisites),
        status=status,
        exercise_spec=exercise_spec,
        source=source,
    )


def _validate_question(value: Any, index: int) -> Question:
    field = f"questions[{index}]"
    _require(isinstance(value, dict), f"{field} must be an object")
    question_id = _require_str(value.get("id"), f"{field}.id")
    skill_id = _require_str(value.get("skill_id"), f"{field}.skill_id")
    kind = value.get("kind")
    _require(kind in QUESTION_KINDS, f"{field}.kind must be one of {QUESTION_KINDS}")
    prompt = _require_str(value.get("prompt"), f"{field}.prompt")
    answer_raw = value.get("answer")
    _require(isinstance(answer_raw, dict), f"{field}.answer must be an object")
    answer_kind = answer_raw.get("kind")
    _require(answer_kind in ANSWER_KINDS,
             f"{field}.answer.kind must be one of {ANSWER_KINDS}")
    answer_value = answer_raw.get("value")
    _require(isinstance(answer_value, str) and answer_value.strip() != "",
             f"{field}.answer.value must be a non-empty string")
    _require(ans_ok(answer_value, answer_kind),
             f"{field}.answer.value must be a valid literal for answer kind {answer_kind!r}")
    answer_intent = answer_raw.get("intent")
    _require(
        answer_intent is None or answer_intent in SUPPORTED_ANSWER_INTENTS,
        f"{field}.answer.intent must be one of {SUPPORTED_ANSWER_INTENTS} or null",
    )
    if answer_intent is not None:
        _require(answer_kind == "expression",
                 f"{field}.answer.intent is only defined for expression answers")
        # The authored intent must hold for the authored key itself: an
        # expanded-intent expression answer must be a fully expanded literal.
        if answer_intent == "expanded":
            _require(_is_structurally_expanded(answer_value.strip()),
                     f"{field}.answer.value must be fully expanded for the expanded intent")
    else:
        # The symbolic_equivalence family authorses an expanded-form intent;
        # a graph-authored question for it must carry it explicitly.
        if kind == "symbolic_equivalence":
            _require(False,
                     f"{field}.answer.intent must be \"expanded\" for family {kind!r}")
    seed = value.get("seed")
    _require(seed is None or (isinstance(seed, int) and not isinstance(seed, bool)),
             f"{field}.seed must be an integer or null")
    return Question(
        id=question_id,
        skill_id=skill_id,
        kind=kind,
        prompt=prompt,
        answer=AnswerSpec(
            kind=answer_kind,
            value=answer_value.strip(),
            intent=answer_intent,
        ),
        seed=seed,
    )


def _is_structurally_expanded(value: object) -> bool:
    """True iff ``value`` is a fully expanded one-variable literal."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        from .symbolic import is_expanded_form, parse_expression

        return is_expanded_form(parse_expression(value))
    except Exception:
        return False


def ans_ok(value: object, kind: str = "integer") -> bool:
    """Whether ``value`` is a valid literal for the given answer kind."""
    if kind == "expression":
        if not isinstance(value, str) or not value.strip():
            return False
        try:
            from .symbolic import parse_expression

            parse_expression(value)
            return True
        except Exception:
            return False
    if kind == "matrix":
        # Only the bounded exact matrix grammar is accepted; the parser never
        # evaluates text and raises a fixed, sanitised ValueError. Graph
        # authoring uses the matrix_transpose family's fixed 2..3 envelope, so
        # the parser's wider 1..3 grammar is narrowed here for authored keys.
        if not isinstance(value, str) or not value.strip():
            return False
        try:
            parsed = parse_matrix_literal(value)
        except ValueError:
            return False
        rows = len(parsed)
        columns = len(parsed[0])
        return (
            MATRIX_TRANSPOSE_MIN_DIMENSION
            <= rows
            <= MATRIX_TRANSPOSE_MAX_DIMENSION
            and MATRIX_TRANSPOSE_MIN_DIMENSION
            <= columns
            <= MATRIX_TRANSPOSE_MAX_DIMENSION
        )
    try:
        parse_numeric(value, what="answer.value")
        return True
    except ValueError:
        return False


def _validate_checkpoint(value: Any, index: int) -> CheckpointSpec:
    field = f"checkpoints[{index}]"
    _require(isinstance(value, dict), f"{field} must be an object")
    checkpoint_id = _require_str(value.get("id"), f"{field}.id")
    skill_id = _require_str(value.get("skill_id"), f"{field}.skill_id")
    question_ids = _require_str_list(
        value.get("question_ids", []), f"{field}.question_ids"
    )
    min_correct = _require_int(value.get("min_correct"), f"{field}.min_correct")
    total = _require_int(value.get("total"), f"{field}.total")
    _require(min_correct >= 1, f"{field}.min_correct must be >= 1")
    _require(total >= 1, f"{field}.total must be >= 1")
    _require(min_correct <= total, f"{field}.min_correct must be <= total")
    return CheckpointSpec(
        id=checkpoint_id,
        skill_id=skill_id,
        question_ids=tuple(question_ids),
        min_correct=min_correct,
        total=total,
    )


def validate_graph_structural(raw: Any) -> None:
    """Structural validation: shape, types, enums, spec/answer whitelists."""
    _require(isinstance(raw, dict), "graph must be an object")
    _require(isinstance(raw.get("version"), int) and not isinstance(raw.get("version"), bool) and raw["version"] >= 1,
             "version must be an integer >= 1")
    profile = _validate_profile(raw.get("profile"))

    strands = raw.get("strands")
    _require(isinstance(strands, list) and len(strands) > 0, "strands must be a non-empty list")
    for i, strand in enumerate(strands):
        _require(isinstance(strand, dict), f"strands[{i}] must be an object")
        _require_str(strand.get("id"), f"strands[{i}].id")
        _require_str(strand.get("name"), f"strands[{i}].name")

    skills = raw.get("skills")
    _require(isinstance(skills, list) and len(skills) > 0, "skills must be a non-empty list")
    for i, skill in enumerate(skills):
        _validate_skill(skill, i)

    questions = raw.get("questions")
    _require(isinstance(questions, list), "questions must be a list")
    for i, question in enumerate(questions):
        _validate_question(question, i)

    checkpoints = raw.get("checkpoints")
    _require(isinstance(checkpoints, list), "checkpoints must be a list")
    for i, checkpoint in enumerate(checkpoints):
        _validate_checkpoint(checkpoint, i)


def validate_graph_semantic(raw: Any) -> None:
    """Graph-level validation: duplicates, dangling refs, cycles, alignment."""
    validate_graph_structural(raw)

    # duplicate ids
    def _dup_check(ids: Iterable[str], what: str) -> None:
        seen: set[str] = set()
        for i in ids:
            if i in seen:
                raise GraphValidationError(f"duplicate {what} id {i!r}")
            seen.add(i)

    skill_ids = [s["id"] for s in raw["skills"]]
    question_ids = [q["id"] for q in raw["questions"]]
    checkpoint_ids = [c["id"] for c in raw["checkpoints"]]
    strand_ids = [s["id"] for s in raw["strands"]]
    _dup_check(skill_ids, "skill")
    _dup_check(question_ids, "question")
    _dup_check(checkpoint_ids, "checkpoint")
    _dup_check(strand_ids, "strand")

    skills_by_id = {s["id"]: s for s in raw["skills"]}
    questions_by_id = {q["id"]: q for q in raw["questions"]}
    strand_set = set(strand_ids)

    # strand existence
    for skill in raw["skills"]:
        _require(skill["strand"] in strand_set,
                 f"skill {skill['id']!r} references unknown strand {skill['strand']!r}")

    # prerequisite existence
    for skill in raw["skills"]:
        for prereq in skill["prerequisites"]:
            _require(prereq in skills_by_id,
                     f"skill {skill['id']!r} has prerequisite {prereq!r} which does not exist")

    # cycle detection (Kahn's): in_degree = number of unmet prerequisites
    in_degree = {}
    for skill in raw["skills"]:
        in_degree[skill["id"]] = len(skill["prerequisites"])
    children: dict[str, list[str]] = {sid: [] for sid in skills_by_id}
    for skill in raw["skills"]:
        for prereq in skill["prerequisites"]:
            children[prereq].append(skill["id"])
    from collections import deque
    queue = deque([sid for sid, d in in_degree.items() if d == 0])
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for child in children[node]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                queue.append(child)
    _require(visited == len(skills_by_id), "curriculum graph contains a prerequisite cycle")

    # questions must reference a playable skill
    for q in raw["questions"]:
        skill = skills_by_id.get(q["skill_id"])
        _require(skill is not None,
                 f"question {q['id']!r} references unknown skill {q['skill_id']!r}")
        assert skill is not None
        _require(skill["status"] == "playable",
                 f"question {q['id']!r} references pending skill {q['skill_id']!r}")

    # checkpoints alignment
    for c in raw["checkpoints"]:
        skill = skills_by_id.get(c["skill_id"])
        _require(skill is not None,
                 f"checkpoint {c['id']!r} references unknown skill {c['skill_id']!r}")
        assert skill is not None
        _require(skill["status"] == "playable",
                 f"checkpoint {c['id']!r} references pending skill {c['skill_id']!r}")
        for qid in c["question_ids"]:
            q = questions_by_id.get(qid)
            _require(q is not None,
                     f"checkpoint {c['id']!r} references unknown question {qid!r}")
            assert q is not None
            _require(q["skill_id"] == skill["id"],
                     f"checkpoint {c['id']!r} references question {qid!r} "
                     f"which belongs to {q['skill_id']!r}, not {skill['id']!r}")
        if c["question_ids"]:
            _require(len(c["question_ids"]) == c["total"],
                     f"checkpoint {c['id']!r} has total {c['total']} but "
                     f"{len(c['question_ids'])} question ids")

    # exactly one checkpoint per playable skill
    playable_ids = {s["id"] for s in raw["skills"] if s["status"] == "playable"}
    checkpoint_skill_ids = [c["skill_id"] for c in raw["checkpoints"]]
    for sid in playable_ids:
        n = checkpoint_skill_ids.count(sid)
        _require(n == 1, f"playable skill {sid!r} must have exactly one checkpoint (found {n})")


def load_graph(path) -> CurriculumGraph:
    """Load and validate a curriculum graph from a JSON file."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GraphValidationError(f"cannot parse graph JSON: {exc}") from exc
    except OSError as exc:
        raise GraphValidationError(f"cannot read graph file: {exc}") from exc

    validate_graph_semantic(raw)

    strands = tuple(Strand(id=s["id"], name=s["name"]) for s in raw["strands"])
    skills = {
        s["id"]: _validate_skill(s, i) for i, s in enumerate(raw["skills"])
    }
    questions = {
        q["id"]: _validate_question(q, i) for i, q in enumerate(raw["questions"])
    }
    checkpoints = {
        c["id"]: _validate_checkpoint(c, i) for i, c in enumerate(raw["checkpoints"])
    }
    profile = _validate_profile(raw["profile"])
    return CurriculumGraph(
        version=raw["version"],
        profile=profile,
        strands=strands,
        skills=skills,
        questions=questions,
        checkpoints=checkpoints,
        source_url=raw["profile"].get("source_url", ""),
    )
