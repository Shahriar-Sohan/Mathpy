"""Computed coverage: playable vs pending CBSE coverage.

Coverage is *derived*, never invented — a skill counts as playable coverage
only when it is explicitly marked ``playable`` in the graph and validates.
Pending skills are reported explicitly with their formative-only status so
the UI and the report never claim more than is true.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping, Tuple

from .contracts import CoverageReport, CurriculumGraph
from .graph import load_graph

_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "curriculum"
_DEFAULT_GRAPH_NAME = "cbse-041-2026-27.graph.json"


def default_graph_path() -> Path:
    """Resolve the default graph JSON path.

    ``MATHMENTOR_DATA_DIR`` may redirect the directory for deployments.
    """
    data_dir_override = os.environ.get("MATHMENTOR_DATA_DIR")
    data_dir = Path(data_dir_override) if data_dir_override else _DEFAULT_DATA_DIR
    return data_dir / _DEFAULT_GRAPH_NAME


def load_default_graph(path=None) -> CurriculumGraph:
    """Load and validate the default versioned graph."""
    p = Path(path) if path is not None else default_graph_path()
    return load_graph(p)


def coverage_report(graph: CurriculumGraph) -> CoverageReport:
    """Compute the playable/pending coverage summary for a validated graph."""
    playable = [s for s in graph.skills.values() if s.status == "playable"]
    pending = [s for s in graph.skills.values() if s.status == "pending"]

    strands_by_id: dict[str, dict] = {}
    for strand in graph.strands:
        strands_by_id[strand.id] = {
            "id": strand.id,
            "name": strand.name,
            "total": 0,
            "playable": 0,
            "pending": 0,
        }
    for skill in graph.skills.values():
        bucket = strands_by_id.get(skill.strand)
        if bucket is not None:
            bucket["total"] += 1
            if skill.status == "playable":
                bucket["playable"] += 1
            else:
                bucket["pending"] += 1

    formative_only = frozenset(
        skill.id for skill in pending if skill.source is not None and skill.source.formative_only
    )

    return CoverageReport(
        total_skills=len(graph.skills),
        playable_skills=len(playable),
        pending_skills=len(pending),
        playable_skill_ids=frozenset(s.id for s in playable),
        pending_skill_ids=frozenset(s.id for s in pending),
        formative_only_pending_skill_ids=formative_only,
        strands=tuple(strands_by_id.values()),
    )
