"""TDD tests for the curriculum manifest / coverage computation."""
import json
import tempfile
from pathlib import Path

from mathmentor.graph import load_graph, validate_graph_semantic, validate_graph_structural
from mathmentor.manifest import coverage_report, load_default_graph


def _tmp_graph_file(d):
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(d, tmp)
    tmp.close()
    return tmp.name


def _graph_with_playable_and_pending():
    return {
        "version": 1,
        "profile": {
            "id": "test-profile",
            "name": "Test profile",
            "board": "CBSE",
            "year": 2026,
            "source_url": "https://example.test/syllabus.pdf",
        },
        "strands": [{"id": "s1", "name": "Strand one"}],
        "skills": [
            {
                "id": "a",
                "title": "Playable skill",
                "strand": "s1",
                "prerequisites": [],
                "status": "playable",
                "exercise_spec": {
                    "family": "count_items",
                    "context": "counters",
                    "min_value": 2,
                    "max_value": 10,
                },
                "source": {
                    "profile": "test-profile",
                    "year": 2026,
                    "section": "Class XI - Unit I",
                    "page": "2",
                    "formative_only": False,
                    "required": True,
                },
            },
            {
                "id": "b",
                "title": "Pending skill",
                "strand": "s1",
                "prerequisites": ["a"],
                "status": "pending",
                "exercise_spec": None,
                "source": {
                    "profile": "test-profile",
                    "year": 2026,
                    "section": "Class XI - Unit II",
                    "page": None,
                    "formative_only": True,
                    "required": False,
                },
            },
        ],
        "questions": [],
        "checkpoints": [
            {
                "id": "ckpt.a",
                "skill_id": "a",
                "question_ids": [],
                "min_correct": 1,
                "total": 1,
            },
        ],
    }


def test_coverage_report_counts_playable_and_pending():
    d = _graph_with_playable_and_pending()
    path = _tmp_graph_file(d)
    graph = load_graph(path)
    report = coverage_report(graph)
    assert report.total_skills == 2
    assert report.playable_skills == 1
    assert report.pending_skills == 1
    assert report.strands[0]["total"] == 2
    assert report.strands[0]["playable"] == 1
    assert report.strands[0]["pending"] == 1


def test_pending_skills_are_not_playable_coverage():
    d = _graph_with_playable_and_pending()
    path = _tmp_graph_file(d)
    graph = load_graph(path)
    report = coverage_report(graph)
    assert "b" not in report.playable_skill_ids
    assert "a" in report.playable_skill_ids


def test_formative_only_pending_is_distinguished():
    d = _graph_with_playable_and_pending()
    path = _tmp_graph_file(d)
    graph = load_graph(path)
    report = coverage_report(graph)
    assert "b" in report.formative_only_pending_skill_ids
    assert "a" not in report.formative_only_pending_skill_ids


def test_pending_coverage_is_explicitly_zero_playable_for_that_skill():
    d = _graph_with_playable_and_pending()
    path = _tmp_graph_file(d)
    graph = load_graph(path)
    report = coverage_report(graph)
    assert report.playable_skill_ids == {"a"}


def test_default_graph_loads_and_reports_real_coverage():
    graph = load_default_graph()
    report = coverage_report(graph)
    # The data file must be playable for counting/equal groups/symbolic equivalence/determinant 2x2/fraction parts/place value/signed number order/matrix entries
    # and partial for the rest.
    assert report.total_skills == 17
    assert report.playable_skills == 10
    assert report.pending_skills == 7
    assert "sn.counting" in report.playable_skill_ids
    assert "sn.equal_groups" in report.playable_skill_ids
    assert "sn.unit-ii.symbolic-equivalence" in report.playable_skill_ids
    assert "sn.unit-ii.determinant-2x2" in report.playable_skill_ids
    assert "sn.unit-ii.matrix-entry" in report.playable_skill_ids
    assert "sn.fraction_parts" in report.playable_skill_ids
    assert "sn.place_value" in report.playable_skill_ids
    assert "sn.signed_number_order" in report.playable_skill_ids
    assert report.pending_skills > 0
