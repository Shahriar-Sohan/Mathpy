"""TDD tests for the versioned curriculum graph loader/validator."""
import json
import tempfile
from pathlib import Path

import pytest

from mathmentor.errors import GraphValidationError
from mathmentor.graph import (
    load_graph,
    validate_graph_semantic,
    validate_graph_structural,
)
from mathmentor.contracts import CurriculumGraph


def _base_graph_dict():
    return {
        "version": 1,
        "profile": {
            "id": "test-profile",
            "name": "Test profile",
            "board": "CBSE",
            "year": 2026,
            "source_url": "https://example.test/syllabus.pdf",
        },
        "strands": [
            {"id": "number-foundations", "name": "Number foundations"},
        ],
        "skills": [
            {
                "id": "sn.counting",
                "title": "Counting objects",
                "strand": "number-foundations",
                "prerequisites": [],
                "status": "playable",
                "exercise_spec": {
                    "family": "count_items",
                    "context": "counters",
                    "min_value": 2,
                    "max_value": 20,
                },
                "source": None,
            },
            {
                "id": "sn.equal_groups",
                "title": "Equal groups",
                "strand": "number-foundations",
                "prerequisites": ["sn.counting"],
                "status": "playable",
                "exercise_spec": {
                    "family": "equal_groups",
                    "context": "counters",
                    "min_value": 2,
                    "max_value": 9,
                    "min_groups": 2,
                    "max_groups": 5,
                },
                "source": None,
            },
        ],
        "questions": [],
        "checkpoints": [
            {
                "id": "ckpt.counting",
                "skill_id": "sn.counting",
                "question_ids": [],
                "min_correct": 1,
                "total": 1,
            },
            {
                "id": "ckpt.equal_groups",
                "skill_id": "sn.equal_groups",
                "question_ids": [],
                "min_correct": 1,
                "total": 1,
            },
        ],
    }


def _write_tmp(graph_dict):
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    )
    json.dump(graph_dict, tmp)
    tmp.close()
    return tmp.name


def test_base_graph_loads_and_validates():
    path = _write_tmp(_base_graph_dict())
    graph = load_graph(path)
    assert isinstance(graph, CurriculumGraph)
    assert graph.version == 1
    assert graph.profile.id == "test-profile"
    assert set(graph.skills) == {"sn.counting", "sn.equal_groups"}
    assert set(graph.checkpoints) == {"ckpt.counting", "ckpt.equal_groups"}


def test_actual_default_graph_is_version_5():
    """The actual public graph (not the synthetic fixture) must load as v5."""
    from mathmentor.manifest import load_default_graph

    graph = load_default_graph()
    assert graph.version == 5


def test_duplicate_skill_id_rejected():
    d = _base_graph_dict()
    d["skills"].append(dict(d["skills"][0]))
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_duplicate_question_id_rejected():
    d = _base_graph_dict()
    d["questions"] = [
        {"id": "q.1", "skill_id": "sn.counting", "kind": "count_items",
         "prompt": "Count the counters: ● ● ●",
         "answer": {"kind": "integer", "value": "3"}},
        {"id": "q.1", "skill_id": "sn.counting", "kind": "count_items",
         "prompt": "Count the counters: ● ●",
         "answer": {"kind": "integer", "value": "2"}},
    ]
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_semantic(d)
    assert "q.1" in str(exc.value)


def test_missing_prerequisite_rejected():
    d = _base_graph_dict()
    d["skills"][1]["prerequisites"] = ["sn.nonexistent"]
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_semantic(d)
    assert "sn.nonexistent" in str(exc.value)


def test_cycle_rejected():
    d = _base_graph_dict()
    d["skills"][1]["prerequisites"] = ["sn.counting"]
    d["skills"][0]["prerequisites"] = ["sn.equal_groups"]
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_semantic(d)
    assert "cycle" in str(exc.value).lower()


def test_unknown_status_rejected():
    d = _base_graph_dict()
    d["skills"][0]["status"] = "broken"
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_structural(d)
    assert "status" in str(exc.value).lower()


def test_invalid_exercise_spec_rejected():
    d = _base_graph_dict()
    d["skills"][0]["exercise_spec"]["family"] = "bogus_family"
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_structural(d)
    assert "family" in str(exc.value).lower()


def test_invalid_answer_key_rejected():
    d = _base_graph_dict()
    d["questions"] = [
        {"id": "q.bad", "skill_id": "sn.counting", "kind": "count_items",
         "prompt": "Count the counters: ●",
         "answer": {"kind": "integer", "value": "not-a-number"}},
    ]
    with pytest.raises(GraphValidationError) as exc:
        validate_graph_semantic(d)
    assert "q.bad" in str(exc.value) or "answer" in str(exc.value).lower()


def test_unknown_checkpoint_skill_rejected():
    d = _base_graph_dict()
    d["checkpoints"].append({
        "id": "ckpt.ghost", "skill_id": "sn.ghost",
        "question_ids": [], "min_correct": 1, "total": 1,
    })
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_checkpoint_question_id_mismatch_rejected():
    d = _base_graph_dict()
    d["questions"] = [
        {"id": "q.ok", "skill_id": "sn.counting", "kind": "count_items",
         "prompt": "Count the counters: ● ●",
         "answer": {"kind": "integer", "value": "2"}},
    ]
    d["checkpoints"][0]["question_ids"] = ["q.other"]
    d["checkpoints"][0]["total"] = 1
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_pending_skill_may_not_be_playable_with_spec():
    d = _base_graph_dict()
    d["skills"][1]["status"] = "pending"
    # pending skill still carries an exercise spec -> malformed
    with pytest.raises(GraphValidationError):
        validate_graph_structural(d)


def test_playable_skill_without_spec_rejected():
    d = _base_graph_dict()
    d["skills"][0]["exercise_spec"] = None
    with pytest.raises(GraphValidationError):
        validate_graph_structural(d)


def test_missing_top_level_key_rejected():
    d = _base_graph_dict()
    del d["version"]
    with pytest.raises(GraphValidationError):
        validate_graph_structural(d)


def test_bad_json_rejected():
    path = _write_tmp("not json at all")
    # overwrite with invalid JSON text
    p = Path(path)
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(GraphValidationError):
        load_graph(path)


def test_skill_with_unknown_strand_rejected():
    d = _base_graph_dict()
    d["skills"][0]["strand"] = "no-such-strand"
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_checkpoint_min_correct_beyond_total_rejected():
    d = _base_graph_dict()
    d["checkpoints"][0]["min_correct"] = 3
    d["checkpoints"][0]["total"] = 2
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_min_correct_zero_rejected():
    d = _base_graph_dict()
    d["checkpoints"][0]["min_correct"] = 0
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_answer_kind_unknown_rejected():
    d = _base_graph_dict()
    d["questions"] = [
        {"id": "q.kind", "skill_id": "sn.counting", "kind": "count_items",
         "prompt": "Count the counters: ●",
         "answer": {"kind": "matrix", "value": "1"}},
    ]
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_pending_skill_with_checkpoint_rejected():
    d = _base_graph_dict()
    d["skills"][0]["status"] = "pending"
    d["skills"][0]["exercise_spec"] = None
    with pytest.raises(GraphValidationError):
        validate_graph_semantic(d)


def test_load_graph_returns_frozen_contract_objects():
    path = _write_tmp(_base_graph_dict())
    graph = load_graph(path)
    assert isinstance(graph.skills["sn.counting"].prerequisites, tuple)
    with pytest.raises(Exception):
        graph.skills["sn.counting"].title = "changed"  # frozen dataclass
