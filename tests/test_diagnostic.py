"""TDD tests for the persisted beginner placement diagnostic (F2g).

Covers:
* the pure module: tier bounds inside the graph, distinct prompts, first
  question manageable (2..5 counters), evidence-gated progression with
  dependent skills gated on the prerequisite being demonstrated in the run,
  strengths/gaps/partial/not-assessed separation, run completion;
* the persisted store flow: run/question creation, one-shot grading,
  completion, restart-from-beginning isolation, privacy, and the
  no-unlock / no-mastery / no-review-seeding contract.

Clock injection drives determinism (fake clock fixture).
"""
import re
import pytest
from fastapi.testclient import TestClient

from mathmentor import diagnostic as diag
from mathmentor.api import create_app
from mathmentor.manifest import load_default_graph
from mathmentor.store import Store


# --- clock / app fixtures ───────────────────────────────────────────────────

class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


@pytest.fixture()
def clock():
    return FakeClock("2026-12-02T09:00:00Z")


@pytest.fixture()
def graph():
    return load_default_graph()


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "mathmentor.db"


@pytest.fixture()
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


def _private_questions(store, run_id):
    raw = store.diagnostic(run_id)
    assert raw is not None
    return raw["questions"]


def _private_answer(store, run_id, position):
    q = next(q for q in _private_questions(store, run_id) if int(q["position"]) == position)
    return q["answer_value"]


def _start(client, kind="start"):
    resp = client.post("/api/diagnostic/start", json={"kind": kind})
    assert resp.status_code == 200
    return resp.json()


def _answer(client, run_id, raw_answer):
    resp = client.post(f"/api/diagnostic/{run_id}/answer", json={"answer": raw_answer})
    assert resp.status_code == 200
    return resp.json()


def _current_answer(client, store, run_id):
    view = client.get(f"/api/diagnostic/{run_id}").json()
    cur = view["current"]
    assert cur is not None
    return _private_answer(store, run_id, cur["position"])


# --- pure module: generation ────────────────────────────────────────────────

def test_generated_questions_cover_scope_in_order(graph):
    questions = diag.generate_questions(graph)
    assert [q["position"] for q in questions] == list(range(6))
    assert [q["skill_id"] for q in questions] == [
        "sn.counting", "sn.counting", "sn.counting",
        "sn.equal_groups", "sn.equal_groups", "sn.equal_groups",
    ]
    assert [q["tier_name"] for q in questions] == [
        "easy", "medium", "hard", "easy", "medium", "hard",
    ]


def test_generated_tier_bounds_stay_inside_graph_spec(graph):
    questions = diag.generate_questions(graph)
    for q in questions:
        if q["family"] == "count_items":
            dots = q["prompt"].count("●")
            if q["tier_name"] == "easy":
                assert 2 <= dots <= 5
            elif q["tier_name"] == "medium":
                assert 6 <= dots <= 12
            else:
                assert 13 <= dots <= 20
        else:  # equal_groups
            m = re.search(r"You have (\d+) counters\. Divide them into (\d+) equal groups", q["prompt"])
            assert m is not None
            total, groups = int(m.group(1)), int(m.group(2))
            per_group = int(q["answer_value"])
            assert per_group * groups == total
            if q["tier_name"] == "easy":
                assert 2 <= per_group <= 4 and 2 <= groups <= 3
            elif q["tier_name"] == "medium":
                assert 4 <= per_group <= 6 and 3 <= groups <= 4
            else:
                assert 6 <= per_group <= 9 and 4 <= groups <= 5


def test_first_question_is_manageable(graph):
    questions = diag.generate_questions(graph)
    first = questions[0]
    assert first["skill_id"] == "sn.counting"
    assert first["tier_name"] == "easy"
    # the manageable first counting question: at most 5 counters
    assert first["prompt"].count("●") <= 5


def test_prompts_are_distinct_within_a_run(graph):
    questions = diag.generate_questions(graph)
    prompts = [q["prompt"] for q in questions]
    assert len(set(prompts)) == len(prompts)


def test_questions_are_distinct_across_runs(graph):
    a = diag.generate_questions(graph)
    b = diag.generate_questions(graph)
    prompts_a = {q["prompt"] for q in a}
    prompts_b = {q["prompt"] for q in b}
    # astronomically unlikely to collide across runs; distinctness guaranteed anyway
    assert prompts_a != prompts_b


def test_tier_sequence_rejects_pending_skill_graph():
    class FakeSkill:
        def __init__(self, sid):
            self.id = sid
            self.status = "pending"
            self.exercise_spec = None

    class FakeGraph:
        def __init__(self, skills):
            self.skills = skills

    skills = {sid: FakeSkill(sid) for sid in diag.DIAGNOSTIC_SCOPE}
    skills["sn.equal_groups"].status = "playable"
    from mathmentor.contracts import ExerciseSpec, SkillNode
    skills["sn.equal_groups"] = SkillNode(
        id="sn.equal_groups", title="Equal groups", strand="number-foundations",
        prerequisites=("sn.counting",), status="playable",
        exercise_spec=ExerciseSpec(family="equal_groups", context="counters",
                                   min_value=2, max_value=9, min_groups=2, max_groups=5),
        source=None,
    )
    with pytest.raises(diag.DiagnosticError):
        diag.tier_sequence(FakeGraph(skills))


def test_tier_sequence_rejects_missing_skill():
    class FakeGraph:
        skills = {}

    with pytest.raises(diag.DiagnosticError):
        diag.tier_sequence(FakeGraph())


def test_tier_bounds_reject_out_of_spec_bounds():
    from mathmentor.contracts import ExerciseSpec
    spec = ExerciseSpec(family="count_items", context="counters", min_value=2, max_value=5)
    tier = diag.DiagnosticTier(2, "hard", "count_items", "counters", 13, 20)
    with pytest.raises(diag.DiagnosticError):
        diag._validate_tier_bounds(spec, tier)


# --- pure module: progression ─────────────────────────────────────────────

def _row(position, skill, tier_name, tier, correct, graded=1, verified=0, submitted_at="2026-12-02T09:00:00Z"):
    return {
        "position": position,
        "skill_id": skill,
        "tier": tier,
        "tier_name": tier_name,
        "family": "count_items",
        "prompt": "prompt",
        "answer_value": "1",
        "seed": 1,
        "correct": correct,
        "graded": graded,
        "verified": verified,
        "submitted_at": submitted_at,
    }


def _pending_row(position, skill, tier_name, tier):
    return {
        "position": position,
        "skill_id": skill,
        "tier": tier,
        "tier_name": tier_name,
        "family": "count_items",
        "prompt": "prompt",
        "answer_value": "1",
        "seed": 1,
        "correct": None,
        "graded": 0,
        "verified": 0,
        "submitted_at": None,
    }


def test_current_position_initially_zero(graph):
    rows = diag.generate_questions(graph)
    rows = [{**r, "correct": None, "graded": 0, "verified": 0, "submitted_at": None} for r in rows]
    assert diag.current_position(rows, graph) == 0


def test_current_position_advances_on_verified_correct(graph):
    rows = diag.generate_questions(graph)
    for r in rows:
        r["correct"] = None
        r["graded"] = 0
        r["verified"] = 0
        r["submitted_at"] = None
    rows[0] = _row(0, "sn.counting", "easy", 0, 1, graded=1, verified=1)
    rows[1] = _pending_row(1, "sn.counting", "medium", 1)
    assert diag.current_position(rows, graph) == 1


def test_current_position_skips_failed_skill(graph):
    """A failed prerequisite ends the run: the dependent skill is never exposed."""
    rows = diag.generate_questions(graph)
    for r in rows:
        r["correct"] = None
        r["graded"] = 0
        r["verified"] = 0
        r["submitted_at"] = None
    rows[0] = _row(0, "sn.counting", "easy", 0, 0, graded=1, verified=0)
    assert diag.current_position(rows, graph) is None  # counting gap -> run ends


def test_current_position_dependent_skill_stays_hidden_while_prerequisite_partial(graph):
    """While the prerequisite is still running, the dependent skill stays hidden."""
    rows = diag.generate_questions(graph)
    for r in rows:
        r["correct"] = None
        r["graded"] = 0
        r["verified"] = 0
        r["submitted_at"] = None
    rows[0] = _row(0, "sn.counting", "easy", 0, 1, graded=1, verified=1)
    assert diag.current_position(rows, graph) == 1  # counting medium, not equal_groups


def test_evaluate_run_dependent_not_assessed_after_prerequisite_gap(graph):
    """The dependent skill is not assessed once the prerequisite is a gap."""
    questions = diag.generate_questions(graph)
    rows = [{**q, "correct": None, "graded": 0, "verified": 0, "submitted_at": None} for q in questions]
    rows[0] = _row(0, "sn.counting", "easy", 0, 0, graded=1, verified=0)
    results = diag.evaluate_run(graph, rows)
    counts = {s["skill_id"]: s["outcome"] for s in results["per_skill"]}
    assert counts == {"sn.counting": "gap", "sn.equal_groups": "not_assessed"}
    assert results["gaps"][0]["skill_id"] == "sn.counting"
    assert results["not_assessed"][0]["skill_id"] == "sn.equal_groups"


def test_evaluate_run_reports_legacy_dependent_evidence_honestly(graph):
    """Evidence collected in a legacy run (before gating) is preserved and
    reported as-is — it is never silently discarded or relabelled."""
    questions = diag.generate_questions(graph)
    rows = [{**q, "correct": None, "graded": 0, "verified": 0, "submitted_at": None} for q in questions]
    rows[0] = _row(0, "sn.counting", "easy", 0, 0, graded=1, verified=0)
    rows[3] = _row(3, "sn.equal_groups", "easy", 0, 1, graded=1, verified=1)
    rows[4] = _row(4, "sn.equal_groups", "medium", 1, 1, graded=1, verified=1)
    rows[5] = _pending_row(5, "sn.equal_groups", "hard", 2)
    results = diag.evaluate_run(graph, rows)
    by_skill = {s["skill_id"]: s for s in results["per_skill"]}
    assert by_skill["sn.counting"]["outcome"] == "gap"
    assert by_skill["sn.equal_groups"]["outcome"] == "partial"
    assert by_skill["sn.equal_groups"]["passed_tiers"] == 2
    assert by_skill["sn.equal_groups"]["total_tiers"] == 3


def test_current_position_none_when_run_complete(graph):
    rows = diag.generate_questions(graph)
    for i, r in enumerate(rows):
        if r["skill_id"] == "sn.counting":
            # gap at tier 0 -> remaining counting tiers are skipped
            if i == 0:
                rows[i] = _row(0, "sn.counting", "easy", 0, 0, graded=1, verified=0)
            else:
                rows[i] = {**_pending_row(i, "sn.counting", r["tier_name"], r["tier"]), "correct": None}
        else:
            rows[i] = _row(i, "sn.equal_groups", r["tier_name"], r["tier"], 1, graded=1, verified=1)
    assert diag.current_position(rows, graph) is None


# --- pure module: outcomes ────────────────────────────────────────────────

def test_evaluate_skill_strength():
    rows = [_row(0, "sn.counting", "easy", 0, 1), _row(1, "sn.counting", "medium", 1, 1), _row(2, "sn.counting", "hard", 2, 1)]
    result = diag.evaluate_skill(rows)
    assert result["outcome"] == "strength"
    assert result["passed_tiers"] == 3
    assert result["failed_tier"] is None


def test_evaluate_skill_gap_wrong_at_tier_one():
    rows = [_row(0, "sn.counting", "easy", 0, 1), _row(1, "sn.counting", "medium", 1, 0, graded=1, verified=0)]
    result = diag.evaluate_skill(rows)
    assert result["outcome"] == "gap"
    assert result["failed_tier"] == 1
    assert result["failed_tier_name"] == "medium"
    assert result["reason"] == "wrong"
    assert result["passed_tiers"] == 1


def test_evaluate_skill_gap_unverified():
    rows = [_row(0, "sn.counting", "easy", 0, 0, graded=0, verified=0)]
    result = diag.evaluate_skill(rows)
    assert result["outcome"] == "gap"
    assert result["reason"] == "unverified"


def test_evaluate_skill_partial():
    rows = [_row(0, "sn.counting", "easy", 0, 1), _pending_row(1, "sn.counting", "medium", 1), _pending_row(2, "sn.counting", "hard", 2)]
    result = diag.evaluate_skill(rows)
    assert result["outcome"] == "partial"
    assert result["passed_tiers"] == 1


def test_evaluate_skill_not_assessed():
    rows = [_pending_row(i, "sn.counting", "easy", 0) for i in range(3)]
    result = diag.evaluate_skill(rows)
    assert result["outcome"] == "not_assessed"
    assert result["passed_tiers"] == 0


def test_evaluate_run_separates_strengths_gaps_not_assessed(graph):
    questions = diag.generate_questions(graph)
    rows = []
    for q in questions:
        rows.append({**q, "correct": None, "graded": 0, "verified": 0, "submitted_at": None})
    # counting: easy correct, medium wrong -> gap
    rows[0] = _row(0, "sn.counting", "easy", 0, 1, graded=1, verified=1)
    rows[1] = _row(1, "sn.counting", "medium", 1, 0, graded=1, verified=0)
    # equal_groups: completely untouched
    results = diag.evaluate_run(graph, rows)
    counts = {s["skill_id"]: s["outcome"] for s in results["per_skill"]}
    assert counts == {"sn.counting": "gap", "sn.equal_groups": "not_assessed"}
    assert results["gaps"][0]["failed_tier_name"] == "medium"
    assert results["not_assessed"][0]["skill_id"] == "sn.equal_groups"


# --- store / API flow ─────────────────────────────────────────────────────

def test_start_creates_run_with_six_pending_questions(client, store):
    view = _start(client)
    assert view["run"]["status"] == "in_progress"
    assert view["run"]["kind"] == "start"
    assert view["current"]["position"] == 0
    assert view["current"]["skill_id"] == "sn.counting"
    assert view["current"]["tier_name"] == "easy"
    raw = store.diagnostic(view["run"]["id"])
    assert len(raw["questions"]) == 6
    assert all(q["correct"] is None for q in raw["questions"])


def test_view_leaks_nothing_private(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    raw = store.diagnostic(run_id)
    # private key names never appear anywhere in the payload
    text = str(view)
    assert "answer_value" not in text
    assert "seed" not in text
    # pending questions (including their prompts) are withheld — the payload
    # is only the current step and the submitted ones.
    raw_prompts = {q["prompt"] for q in raw["questions"]}
    payload_prompts = set(v["prompt"] for v in view["submitted"])
    if view["current"] is not None:
        payload_prompts.add(view["current"]["prompt"])
    assert payload_prompts <= raw_prompts
    # exactly one prompt is visible for a fresh run: the current, first one
    assert len(payload_prompts) == 1
    assert view["current"]["prompt"] in raw_prompts
    for i, q in enumerate(raw["questions"]):
        assert q["prompt"] in raw_prompts


def test_invalid_kind_rejected_422(client):
    resp = client.post("/api/diagnostic/start", json={"kind": "bogus"})
    assert resp.status_code == 422


def test_reassess_kind_recorded(client):
    view = _start(client, "reassess")
    assert view["run"]["kind"] == "reassess"


def test_latest_diagnostic_returns_most_recent_run(client):
    first = _start(client)["run"]["id"]
    second = _start(client)["run"]["id"]
    assert first != second
    resp = client.get("/api/diagnostic")
    assert resp.json()["run"]["id"] == second


def test_full_run_to_completion(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    # easy correct (counting) -> medium correct -> hard correct
    for _ in range(3):
        view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert view["run"]["status"] == "in_progress"
    counting = next(s for s in view["results"]["per_skill"] if s["skill_id"] == "sn.counting")
    assert counting["outcome"] == "strength"
    # equal_groups: three correct answers
    for _ in range(3):
        view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert view["run"]["status"] == "completed"
    assert view["run"]["completed_at"] is not None
    assert [s["skill_id"] for s in view["results"]["strengths"]] == ["sn.counting", "sn.equal_groups"]
    assert view["results"]["gaps"] == []
    assert view["results"]["not_assessed"] == []


def test_wrong_answer_ends_run_and_reports_gap(client, store):
    """A wrong first answer ends the current run: counting is a gap, the
    dependent skill is never assessed (it is not exposed), the run completes."""
    view = _start(client)
    run_id = view["run"]["id"]
    view = _answer(client, run_id, "999")
    assert view["current"] is None
    assert view["run"]["status"] == "completed"
    gap = view["results"]["gaps"][0]
    assert gap["skill_id"] == "sn.counting"
    assert gap["failed_tier_name"] == "easy"
    assert gap["reason"] == "wrong"
    assert gap["passed_tiers"] == 0
    assert [s["skill_id"] for s in view["results"]["not_assessed"]] == ["sn.equal_groups"]


def test_old_completed_run_evidence_remains_readable(client, store):
    """Old completed runs remain readable via the API and via latest-run view."""
    view = _start(client)
    run_id = view["run"]["id"]
    for _ in range(6):
        view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert view["run"]["status"] == "completed"
    # direct read of the old run
    direct = client.get(f"/api/diagnostic/{run_id}")
    assert direct.status_code == 200
    body = direct.json()
    assert body["run"]["id"] == run_id
    assert body["run"]["status"] == "completed"
    assert body["current"] is None
    assert len(body["submitted"]) == 6
    assert body["results"]["strengths"][0]["skill_id"] == "sn.counting"
    # latest-diagnostic view still resolves to the completed run
    latest = client.get("/api/diagnostic")
    assert latest.json()["run"]["id"] == run_id


def test_partial_run_keeps_current_step_and_hidden_dependent(client, store):
    """A partial run: current step is in counting; equal_groups stays hidden."""
    view = _start(client)
    run_id = view["run"]["id"]
    view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert view["current"]["position"] == 1  # counting medium
    assert view["current"]["skill_id"] == "sn.counting"
    counting = next(x for x in view["results"]["per_skill"] if x["skill_id"] == "sn.counting")
    assert counting["outcome"] == "partial"
    assert counting["passed_tiers"] == 1
    equal_groups = next(x for x in view["results"]["per_skill"] if x["skill_id"] == "sn.equal_groups")
    assert equal_groups["outcome"] == "not_assessed"


def test_wrong_first_answer_does_not_expose_dependent_skill_via_reload(client, store):
    """After reload (fresh GET), the run stays completed — no stale current step."""
    view = _start(client)
    run_id = view["run"]["id"]
    _answer(client, run_id, "999")
    resp = client.get(f"/api/diagnostic/{run_id}")
    assert resp.status_code == 200
    reloaded = resp.json()
    assert reloaded["run"]["status"] == "completed"
    assert reloaded["current"] is None
    assert reloaded["results"]["gaps"][0]["skill_id"] == "sn.counting"


def test_double_submission_is_one_shot(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    _answer(client, run_id, "999")
    # the run is already completed — a second answer is rejected
    resp = client.post(f"/api/diagnostic/{run_id}/answer", json={"answer": "1"})
    assert resp.status_code == 409
    # a wrong answer cannot be re-submitted within the same run either
    resp2 = client.post(f"/api/diagnostic/{run_id}/answer", json={"answer": "999"})
    assert resp2.status_code == 409


def test_reassess_creates_new_evidence_and_preserves_old_run(client, store):
    """Reassess is a new run (new evidence), never destructive."""
    first = _start(client)["run"]["id"]
    _answer(client, first, "999")  # old run ends in a counting gap
    raw_first = store.diagnostic(first)
    assert raw_first is not None
    first_question_count = len(raw_first["questions"])
    assert first_question_count == 6
    raw_first_status = raw_first["run"]["status"]
    assert raw_first_status == "completed"

    second = _start(client, "reassess")
    second_id = second["run"]["id"]
    assert second_id != first
    # old run is untouched: still readable, same status, questions intact
    re_read = store.diagnostic(first)
    assert re_read["run"]["status"] == "completed"
    assert len(re_read["questions"]) == first_question_count
    assert sum(1 for q in re_read["questions"] if q["correct"] is not None) == 1
    # new run starts fresh
    assert second["current"]["position"] == 0
    assert second["run"]["status"] == "in_progress"
    assert second_id != first
    # old run remains readable via the API
    resp = client.get(f"/api/diagnostic/{first}")
    assert resp.status_code == 200
    assert resp.json()["run"]["id"] == first


def test_unparseable_answer_recorded_as_unverified_gap(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    view = _answer(client, run_id, "not-a-number")
    gap = view["results"]["gaps"][0]
    assert gap["reason"] == "unverified"
    # the run ends the same way: counting gap, equal_groups not assessed
    assert view["current"] is None
    assert view["run"]["status"] == "completed"
    assert [x["skill_id"] for x in view["results"]["not_assessed"]] == ["sn.equal_groups"]


def test_completed_run_rejects_further_answers(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    for _ in range(6):
        view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert view["run"]["status"] == "completed"
    resp = client.post(f"/api/diagnostic/{run_id}/answer", json={"answer": "1"})
    assert resp.status_code == 409


def test_unknown_run_404(client):
    resp = client.get("/api/diagnostic/diag_nonexistent")
    assert resp.status_code == 404
    resp = client.post("/api/diagnostic/diag_nonexistent/answer", json={"answer": "1"})
    assert resp.status_code == 404


def test_empty_answer_rejected_422(client):
    view = _start(client)
    run_id = view["run"]["id"]
    resp = client.post(f"/api/diagnostic/{run_id}/answer", json={"answer": "  "})
    assert resp.status_code == 422


def test_start_from_beginning_isolated_from_previous_runs(client, store):
    first = _start(client)["run"]["id"]
    second = _start(client, "reassess")["run"]["id"]
    assert first != second
    raw_first = store.diagnostic(first)
    raw_second = store.diagnostic(second)
    assert raw_first["run"]["status"] == "in_progress"  # untouched, kept
    assert raw_second["run"]["kind"] == "reassess"
    # the old run is still answerable via its own id
    view = _answer(client, first, "999")
    assert view["run"]["id"] == first


def test_diagnostic_never_unlocks_or_masters_or_seeds_reviews(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    for _ in range(2):
        view = _answer(client, run_id, _current_answer(client, store, run_id))
    assert store.mastered("sn.counting") is False
    assert store.review_schedule("sn.counting") is None
    state = client.get("/api/state").json()
    counting = next(s for s in state["skills"] if s["id"] == "sn.counting")
    assert counting["mastered"] is False
    assert counting["eligible"] is True  # unchanged from a pre-diagnostic state


def test_diagnostic_answers_never_leak_private_fields(client, store):
    view = _start(client)
    run_id = view["run"]["id"]
    raw = store.diagnostic(run_id)
    for q in raw["questions"]:
        view = _answer(client, run_id, q["answer_value"])
    # private key names never appear; no pending question is ever returned
    text = str(view)
    assert "answer_value" not in text
    assert "seed" not in text
    assert view["current"] is None
    assert len(view["submitted"]) == 6
    raw_prompts = {q["prompt"] for q in raw["questions"]}
    submitted_prompts = {q["prompt"] for q in view["submitted"]}
    # all and only the submitted questions are visible — never the raw seeds
    assert submitted_prompts == raw_prompts
