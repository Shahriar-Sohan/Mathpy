"""Pure mistake-repair policy (REMEDY-01).

Turns graded-incorrect practice attempts into a bounded, deterministic mistake
list and a worked example that the learner can actually self-check against —
without fabricating a misconception.

This module is deliberately pure: no persistence, no graph lookups, no network.
The store layer applies the graph-aware eligibility filter and the API layer
composes the views. Everything is deterministic: the mistake list is ordered
most-recent-first with ties broken by ascending id, so the same DB always
produces the same view.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

# How many recent mistakes the corrections stage surfaces at a time.
MISTAKE_LIMIT = 5
# Bounded re-roll budget for finding a distinct fresh prompt. Counting prompts
# live in a small space, so the retry is allowed a bounded number of attempts
# and then refuses honestly instead of reusing the old prompt.
RETRY_MAX_GENERATION_ATTEMPTS = 200


class RemediationError(Exception):
    """Base for mistake-repair failures."""


class NotWrongPracticeAttemptError(RemediationError):
    """The attempt is not a graded-incorrect practice mistake."""


class RetryGenerationError(RemediationError):
    """A distinct fresh prompt could not be produced for a known eligible skill."""


def order_attempts(attempts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Most recent first; ties (identical timestamps) broken by id, descending.

    Deterministic regardless of row insertion order, so the corrections stage
    shows the same list on every reload.
    """
    return sorted(
        attempts,
        key=lambda a: (a.get("submitted_at") or "", a.get("id") or ""),
        reverse=True,
    )


def select_mistakes(attempts: List[Dict[str, Any]], limit: Optional[int] = MISTAKE_LIMIT) -> List[Dict[str, Any]]:
    """Pick the graded-incorrect *practice* rows a retry may legitimately target.

    Kept rows are exactly the submitted, practiced, graded-and-wrong attempts
    with a concrete parsed answer — review attempts, unsubmitted rows,
    correct/verified rows, unparseable rows (graded=0) and rows with no
    submitted_at are all excluded. The returned list is bounded and
    most-recent-first.
    """
    kept: List[Dict[str, Any]] = []
    for a in attempts:
        if a.get("attempt_kind", "practice") != "practice":
            continue
        if a.get("status") != "submitted":
            continue
        if int(a.get("graded") or 0) != 1:
            continue
        if int(a.get("correct") or 0) != 0:
            continue
        if a.get("parsed") is None:
            continue
        if not a.get("submitted_at"):
            continue
        kept.append(a)
    kept = order_attempts(kept)
    if limit is not None:
        kept = kept[:limit]
    return kept


def recommend_worked_example(
    skill_id: str,
    skill: Any,
    *,
    eligible_reason_of: Callable[[str], Optional[str]],
    example_of: Callable[[str], Optional[Dict[str, Any]]],
    title_of: Callable[[str], str],
) -> Optional[Dict[str, Any]]:
    """Recommend a worked example for a mistake on ``skill_id``.

    The mistake's own skill is tried first (if it is eligible with an honest
    example), then its prerequisites in authored order — the nearest useful
    eligible prerequisite whose teaching material can actually be shown. The
    result is a view dict, or ``None`` when nothing honest is available. The
    recommendation never invents a misconception or rewrites the authored
    example — it only selects and labels existing material.
    """
    seen: set = set()
    for cid in (skill_id, *(getattr(skill, "prerequisites", None) or ())):
        if cid in seen:
            continue
        seen.add(cid)
        if eligible_reason_of(cid) is not None:
            continue
        example = example_of(cid)
        if not isinstance(example, dict):
            continue
        if cid == skill_id:
            return {
                "skill_id": cid,
                "source": "skill",
                "label": "Worked example — this skill",
                "title": example.get("title"),
                "prompt": example.get("prompt"),
                "steps": list(example.get("steps") or []),
                "answer": example.get("answer"),
            }
        return {
            "skill_id": cid,
            "source": "prerequisite",
            "label": f"Worked example — prerequisite: {title_of(cid)}",
            "title": example.get("title"),
            "prompt": example.get("prompt"),
            "steps": list(example.get("steps") or []),
            "answer": example.get("answer"),
        }
    return None
