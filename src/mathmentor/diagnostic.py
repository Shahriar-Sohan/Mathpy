"""Persisted beginner placement diagnostic (F2g).

A dedicated placement workflow, separate from the gated curriculum. It never
unlocks skills and never counts as mastery — it is placement evidence only,
surfaced separately as strengths / gaps / not-assessed.

Model:
* The diagnostic assesses the beginner skills in spec order
  (``sn.counting`` then ``sn.equal_groups``), one fixed sequence of questions:
  each skill is assessed over three tiers — easy, medium, hard — in tier order.
* Every question is generated server-side (fresh random seed) from a tier-
  bounded spec derived from the skill's graph exercise spec. The first question
  is deliberately the manageable one (easy tier).
* Progression is evidence-gated: a skill only advances to the next (harder)
  tier after a verified-correct answer to the current question. A wrong or
  unverified answer ends that skill's assessment — the gap is recorded with
  the tier and reason, and no harder questions are attempted for that skill.
* Dependent branches are gated on the prerequisite being demonstrated in
  THIS run: a skill is exposed only once every prerequisite inside the
  diagnostic scope has completed with outcome ``strength`` (all tiers
  correct). A prerequisite that is a gap (wrong/unverified) or unattempted
  never exposes the dependent skill — it is reported ``not_assessed`` and the
  run ends. Legacy evidence is never discarded: stored rows are reported
  honestly as they were collected.
* The diagnostic never grants mastery, seeds a review, or unlocks a skill —
  those stay owned by the checkpoint/confirmation workflow.

This module is pure logic: it generates questions and computes results from
plain row dicts and never touches the database. The Store layer owns
persistence; the API layer owns the public payload shapes.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from .content import generate_question
from .contracts import ExerciseSpec, CurriculumGraph
from .errors import GraphValidationError

DIAGNOSTIC_SCOPE = ("sn.counting", "sn.equal_groups")
TIER_NAMES = ("easy", "medium", "hard")
MAX_SEED = 1_000_000
MAX_GENERATION_ATTEMPTS = 200

DIAGNOSTIC_KINDS = ("start", "reassess")

# Tier counts per skill. The diagnostic is intentionally small — a beginner
# placement takes seconds, not a worksheet.
QUESTION_PER_TIER = 1


class DiagnosticError(Exception):
    """Raised when the diagnostic spec cannot be built or generated."""


@dataclass(frozen=True)
class DiagnosticTier:
    """One placement tier inside a skill (bounded easy..hard sub-spec)."""

    index: int
    name: str  # 'easy' | 'medium' | 'hard'
    family: str
    context: str
    min_value: int
    max_value: int
    min_groups: Optional[int] = None
    max_groups: Optional[int] = None


# Engine-authored tier bounds, deliberately inside the graph spec bounds
# (sn.counting: 2..20 counters; sn.equal_groups: per-group 2..9, groups 2..5).
# The first tier of the first skill is the manageable first counting question.
TIERS: dict[str, tuple[DiagnosticTier, ...]] = {
    "sn.counting": (
        DiagnosticTier(0, "easy", "count_items", "counters", 2, 5),
        DiagnosticTier(1, "medium", "count_items", "counters", 6, 12),
        DiagnosticTier(2, "hard", "count_items", "counters", 13, 20),
    ),
    "sn.equal_groups": (
        DiagnosticTier(0, "easy", "equal_groups", "counters", 2, 4, 2, 3),
        DiagnosticTier(1, "medium", "equal_groups", "counters", 4, 6, 3, 4),
        DiagnosticTier(2, "hard", "equal_groups", "counters", 6, 9, 4, 5),
    ),
}


def tier_for(skill_id: str, tier_index: int) -> DiagnosticTier:
    tiers = TIERS.get(skill_id)
    if tiers is None:
        raise DiagnosticError(
            f"skill {skill_id!r} has no diagnostic tiers (expected one of {tuple(TIERS)})"
        )
    if not 0 <= tier_index < len(tiers):
        raise DiagnosticError(
            f"unknown diagnostic tier index {tier_index} for {skill_id!r}"
        )
    return tiers[tier_index]


def tier_sequence(graph: CurriculumGraph) -> list[dict[str, Any]]:
    """Ordered (skill_id, tier) sequence for the whole diagnostic.

    Raises DiagnosticError if a scoped skill is missing, not playable, or its
    tier bounds fall outside its graph spec. This keeps the diagnostic tied to
    the graph as the source of truth for what is playable.
    """
    if graph is None:
        raise DiagnosticError("graph is required")
    sequence: list[dict[str, Any]] = []
    for skill_id in DIAGNOSTIC_SCOPE:
        skill = graph.skills.get(skill_id)
        if skill is None:
            raise DiagnosticError(f"diagnostic skill {skill_id!r} is missing from the graph")
        if skill.status != "playable":
            raise DiagnosticError(
                f"diagnostic skill {skill_id!r} is not playable (status={skill.status!r})"
            )
        spec = skill.exercise_spec
        if spec is None:
            raise DiagnosticError(f"diagnostic skill {skill_id!r} has no exercise spec")
        if spec.family != "count_items" and spec.family != "equal_groups":
            raise DiagnosticError(
                f"diagnostic skill {skill_id!r} has unsupported family {spec.family!r}"
            )
        if skill_id not in TIERS:
            raise DiagnosticError(f"skill {skill_id!r} has no diagnostic tiers")
        for tier in TIERS[skill_id]:
            _validate_tier_bounds(spec, tier)
            sequence.append(
                {
                    "skill_id": skill_id,
                    "tier_index": tier.index,
                    "tier_name": tier.name,
                    "family": tier.family,
                    "tier": tier,
                }
            )
    return sequence


def _validate_tier_bounds(spec: ExerciseSpec, tier: DiagnosticTier) -> None:
    if tier.family != spec.family:
        raise DiagnosticError(
            f"tier {tier.name!r} family {tier.family!r} does not match graph family {spec.family!r}"
        )
    if tier.min_value < spec.min_value or tier.max_value > spec.max_value:
        raise DiagnosticError(
            f"tier {tier.name!r} bounds [{tier.min_value}, {tier.max_value}] fall outside graph spec "
            f"[{spec.min_value}, {spec.max_value}]"
        )
    if spec.family == "equal_groups":
        if tier.min_groups is None or tier.max_groups is None:
            raise DiagnosticError(
                f"tier {tier.name!r} for equal_groups requires min/max groups"
            )
        if spec.min_groups is None or spec.max_groups is None:
            raise DiagnosticError(
                f"graph spec for {spec.family!r} is missing min/max groups"
            )
        if tier.min_groups < spec.min_groups or tier.max_groups > spec.max_groups:
            raise DiagnosticError(
                f"tier {tier.name!r} group bounds [{tier.min_groups}, {tier.max_groups}] fall outside "
                f"graph spec [{spec.min_groups}, {spec.max_groups}]"
            )


def spec_for_tier(tier: DiagnosticTier) -> ExerciseSpec:
    """Build the bounded exercise spec for one tier (nominal context)."""
    return ExerciseSpec(
        family=tier.family,
        context=tier.context,
        min_value=tier.min_value,
        max_value=tier.max_value,
        min_groups=tier.min_groups,
        max_groups=tier.max_groups,
    )


def generate_questions(
    graph: CurriculumGraph,
    *,
    rng=None,
) -> list[dict[str, Any]]:
    """Generate the full question sequence for a fresh diagnostic run.

    Deterministic per-run generation (fresh server-side seeds, distinct
    prompts within the run). Returns private question rows in position order.
    """
    sequence = tier_sequence(graph)
    questions: list[dict[str, Any]] = []
    seen_prompts: set[str] = set()
    for position, entry in enumerate(sequence):
        tier: DiagnosticTier = entry["tier"]
        spec = spec_for_tier(tier)
        attempts = 0
        while True:
            attempts += 1
            if attempts > MAX_GENERATION_ATTEMPTS:
                raise DiagnosticError(
                    f"could not generate a distinct prompt for {tier.family!r} tier {tier.name!r} "
                    f"(after {attempts} attempts)"
                )
            seed = rng() if rng is not None else secrets.randbelow(MAX_SEED)
            try:
                generated = generate_question(spec, seed)
            except GraphValidationError as exc:
                raise DiagnosticError(
                    f"could not generate a question for {tier.family!r} tier {tier.name!r}: {exc}"
                ) from exc
            if generated.prompt in seen_prompts:
                continue
            seen_prompts.add(generated.prompt)
            questions.append(
                {
                    "position": position,
                    "skill_id": entry["skill_id"],
                    "tier": tier.index,
                    "tier_name": tier.name,
                    "family": tier.family,
                    "prompt": generated.prompt,
                    "answer_value": generated.answer.value,
                    "seed": seed,
                }
            )
            break
    return questions


def _in_scope_prerequisites(graph: Optional[CurriculumGraph], skill_id: str) -> list[str]:
    """Prerequisite skill ids that are themselves inside the diagnostic scope.

    These are the only dependencies the diagnostic can gate on — a prerequisite
    outside the scope is not assessed here and therefore cannot block this
    run (it is reported honestly as part of the skill's place in the run).
    """
    if graph is None:
        return []
    skill = graph.skills.get(skill_id)
    if skill is None:
        return []
    return [p for p in skill.prerequisites if p in DIAGNOSTIC_SCOPE]


def _prerequisite_demonstrated(
    graph: Optional[CurriculumGraph],
    skill_id: str,
    outcome_by_skill: dict[str, str],
) -> bool:
    """True only when every in-scope prerequisite ended the run as a
    strength (all tiers correct) — that is the honest "demonstrated" state.
    A gap, partial, or not_assessed prerequisite never demonstrates itself.
    """
    for prereq in _in_scope_prerequisites(graph, skill_id):
        if outcome_by_skill.get(prereq) != "strength":
            return False
    return True


def current_position(
    questions: Sequence[dict[str, Any]],
    graph: Optional[CurriculumGraph] = None,
) -> Optional[int]:
    """The position of the next question to answer (None when done).

    Terminal skills (strength or gap) are skipped entirely: a failed skill
    never lets its harder tiers be presented. Dependent skills are additionally
    gated on their prerequisites being demonstrated IN THIS RUN — a skill
    whose prerequisite has not completed with outcome ``strength`` is not
    exposed at all (it is reported not_assessed and the run ends). Pending
    questions of a running (partial) skill in the prerequisite chain are
    presented in tier order — that is the evidence-gated progression.

    Unknown skill ids that carry no in-scope prerequisites are never blocked.
    """
    by_skill: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        by_skill.setdefault(q["skill_id"], []).append(q)
    skills = sorted(
        by_skill.items(),
        key=lambda item: min(int(r["position"]) for r in item[1]),
    )
    outcome_by_skill: dict[str, str] = {}
    for sid, rows in skills:
        outcome_by_skill[sid] = evaluate_skill(
            sorted(rows, key=lambda r: int(r["position"]))
        )["outcome"]
    for sid, rows in skills:
        outcome = outcome_by_skill[sid]
        if outcome in ("strength", "gap"):
            continue
        if not _prerequisite_demonstrated(graph, sid, outcome_by_skill):
            continue
        for r in rows:
            if r.get("correct") is None:
                return int(r["position"])
    return None


def take_evidence_row(question: dict[str, Any]) -> dict[str, Any]:
    """The per-question result record (evidence of the learner's attempt)."""
    correct = question.get("correct")
    return {
        "position": int(question["position"]),
        "skill_id": question["skill_id"],
        "tier": int(question["tier"]),
        "tier_name": question["tier_name"],
        "family": question["family"],
        "prompt": question["prompt"],
        "correct": bool(correct) if correct is not None else None,
        "graded": bool(question.get("graded")),
        "verified": bool(question.get("verified")),
        "submitted": question.get("submitted_at") is not None or correct is not None,
        "submitted_at": question.get("submitted_at"),
    }


def evaluate_skill(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Per-skill outcome from a skill's question rows (position order).

    Outcomes:
    * ``strength``   — every tier submitted with correct=1.
    * ``gap``        — at least one tier submitted, at least one not correct.
    * ``partial``    — some tier submitted, all correct so far, some pending.
    * ``not_assessed`` — no tier submitted.
    """
    total = len(rows)
    submitted = [r for r in rows if r.get("correct") is not None]
    correct_count = sum(1 for r in submitted if r.get("correct") == 1)
    if not submitted:
        return {
            "outcome": "not_assessed",
            "passed_tiers": 0,
            "total_tiers": total,
            "correct_count": 0,
            "failed_tier": None,
            "failed_tier_name": None,
            "reason": None,
        }
    failed = [r for r in submitted if r.get("correct") != 1]
    passed_tiers = 0
    for r in rows:
        if r.get("correct") == 1:
            passed_tiers += 1
        else:
            break
    if not failed and len(submitted) == total:
        return {
            "outcome": "strength",
            "passed_tiers": passed_tiers,
            "total_tiers": total,
            "correct_count": correct_count,
            "failed_tier": None,
            "failed_tier_name": None,
            "reason": None,
        }
    if not failed:
        return {
            "outcome": "partial",
            "passed_tiers": passed_tiers,
            "total_tiers": total,
            "correct_count": correct_count,
            "failed_tier": None,
            "failed_tier_name": None,
            "reason": None,
        }
    first_failed = failed[0]
    reason = "wrong" if first_failed.get("graded") == 1 else "unverified"
    return {
        "outcome": "gap",
        "passed_tiers": passed_tiers,
        "total_tiers": total,
        "correct_count": correct_count,
        "failed_tier": int(first_failed["tier"]),
        "failed_tier_name": first_failed.get("tier_name"),
        "reason": reason,
    }


def evaluate_run(graph: CurriculumGraph, rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Compute the run's strengths / gaps / not-assessed separation.

    Evidence is reported honestly from the stored rows — a dependent skill
    collected under an older, ungated flow is reported as-is; this function
    never discards or rewrites stored evidence.
    """
    skills = [sid for sid in DIAGNOSTIC_SCOPE]
    by_skill: dict[str, list[dict[str, Any]]] = {sid: [] for sid in skills}
    for row in rows:
        sid = row.get("skill_id")
        if sid in by_skill:
            by_skill[sid].append(row)
    per_skill: list[dict[str, Any]] = []
    strengths: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    partials: list[dict[str, Any]] = []
    not_assessed: list[dict[str, Any]] = []
    for sid, rows_for_skill in by_skill.items():
        rows_for_skill = sorted(rows_for_skill, key=lambda r: int(r["position"]))
        result = evaluate_skill(rows_for_skill)
        skill = graph.skills.get(sid)
        entry = {
            "skill_id": sid,
            "title": skill.title if skill is not None else sid,
            "outcome": result["outcome"],
            "passed_tiers": result["passed_tiers"],
            "total_tiers": result["total_tiers"],
            "correct_count": result["correct_count"],
            "failed_tier": result["failed_tier"],
            "failed_tier_name": result["failed_tier_name"],
            "reason": result["reason"],
        }
        per_skill.append(entry)
        if result["outcome"] == "strength":
            strengths.append(entry)
        elif result["outcome"] == "gap":
            gaps.append(entry)
        elif result["outcome"] == "partial":
            partials.append(entry)
        else:
            not_assessed.append(entry)
    return {
        "strengths": strengths,
        "gaps": gaps,
        "partial": partials,
        "not_assessed": not_assessed,
        "per_skill": per_skill,
        "strength_count": len(strengths),
        "gap_count": len(gaps),
        "not_assessed_count": len(not_assessed),
        "partial_count": len(partials),
    }
