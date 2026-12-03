"""TDD tests for the bounded, non-executing beginner Python labs (PYLAB-01).

Covers: the bounded AST interpreter (never eval/exec), the two labs' starter
programs, limits (input size, loop iterations, integer magnitude, output,
trace events), zero-iteration loops, the 0..4 vs 1..5 teaching distinction,
per-line trace events, the standalone HTML serving, the run endpoint contract,
prerequisite gating (locked cargo 403 / unlocked cargo 200 on a disposable
DB), and that the labs never mutate the DB or inflate mastery.

Contract: ``validate_source`` raises ``LabError`` (parse + static checks);
``trace_program`` never raises and returns a JSON-safe dict with
``ok`` / ``error`` / ``steps`` / ``final`` / ``limits``.
"""
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.python_lab import (
    LABS,
    MAX_INT_MAGNITUDE,
    MAX_LOOP_ITERATIONS,
    MAX_OUTPUT_LINES,
    MAX_RANGE,
    MAX_SOURCE_CHARS,
    MAX_TRACE_EVENTS,
    MAX_VARIABLES,
    LabError,
    get_lab,
    validate_source,
    trace_program,
)


ROVER_STARTER = """# Rover trail — move the rover one step per loop.
step = 1

for i in range(5):
    move(step)

print(step)
print(i)
"""


# --- fixtures / doubles ──────────────────────────────────────────────────────


class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


@pytest.fixture()
def db_path(tmp_path):
    return tmp_path / "mathmentor.db"


@pytest.fixture()
def client(db_path):
    app = create_app(db_path=db_path)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def clock():
    return FakeClock("2026-12-02T09:00:00Z")


@pytest.fixture()
def mastery_client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(mastery_client):
    return mastery_client.app.state.store


def _checkpoint_start(client, skill_id, kind="checkpoint"):
    url = f"/api/skills/{skill_id}/checkpoint"
    if kind == "confirmation":
        url += "/confirmation"
    resp = client.post(url)
    assert resp.status_code == 200, resp.text
    return resp.json()["checkpoint_id"]


def _pass_checkpoint(client, store, skill_id="sn.counting", kind="checkpoint"):
    cid = _checkpoint_start(client, skill_id, kind)
    keys = store.checkpoint_private(cid)
    assert keys, "checkpoint must have private keys"
    resp = client.post(
        f"/api/checkpoints/{cid}/submit",
        json={"answers": [q["answer_value"] for q in keys]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["passed"] is True, resp.text


def _grant_mastery(client, store, clock, skill_id="sn.counting"):
    """Pass checkpoint then confirmation on a strictly later date -> mastered."""
    _pass_checkpoint(client, store, skill_id, "checkpoint")
    clock.set("2026-12-03T09:00:00Z")
    _pass_checkpoint(client, store, skill_id, "confirmation")
    assert store.mastered(skill_id) is True


# --- lab registry ────────────────────────────────────────────────────────────


def test_two_labs_exist_with_expected_skills():
    assert set(LABS) == {"sn.counting", "sn.equal_groups"}
    assert get_lab("sn.counting").slug == "rover"
    assert get_lab("sn.equal_groups").slug == "cargo"
    assert get_lab("sn.unit-ii.symbolic-equivalence") is None


def test_labs_are_not_a_mastery_channel(client):
    # the labs are never allowed to write to the store at all
    store = client.app.state.store
    assert store.stats("sn.counting")["started"] == 0
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": ROVER_STARTER})
    assert resp.status_code == 200, resp.text
    assert store.stats("sn.counting")["started"] == 0
    assert store.mastered("sn.counting") is False
    assert store.mastered("sn.equal_groups") is False


# --- the bounded interpreter: valid programs ────────────────────────────────


def test_starter_program_runs_and_reports_ten_by_zero_to_four():
    result = trace_program(ROVER_STARTER)
    assert result["ok"] is True, result["error"]
    # 5 iterations, i = 0..4 — NOT 1..5
    assert result["final"]["iterations"] == 5
    assert result["final"]["variables"]["i"] == 4
    assert result["final"]["position"] == 5
    assert result["final"]["output"] == ["1", "4"]
    move_steps = [s for s in result["steps"] if s["kind"] == "move"]
    assert len(move_steps) == 5
    assert [s["move_delta"] for s in move_steps] == [1, 1, 1, 1, 1]
    assert [s["iteration"] for s in move_steps] == [0, 1, 2, 3, 4]
    ticks = [s["tick"] for s in result["steps"]]
    assert ticks == sorted(ticks)


def test_zero_iterations_never_advances_the_rover():
    result = trace_program(
        """for i in range(0):
    move(1)
"""
    )
    assert result["ok"] is True, result["error"]
    assert result["final"]["iterations"] == 0
    assert result["final"]["position"] == 0
    assert result["final"]["variables"] == {}
    assert [s for s in result["steps"] if s["kind"] == "move"] == []


def test_empty_loop_does_not_bind_the_loop_variable():
    # like real Python, an empty loop never binds i — the print is a helpful error
    result = trace_program(
        """for i in range(0):
    move(1)
print(i)
"""
    )
    assert result["ok"] is False
    assert result["error"]["line"] is not None
    assert "i" in result["error"]["message"]


def test_loop_with_move_of_loop_index_teaches_zero_to_four_vs_one_to_five():
    zero_to_four = trace_program(
        """for i in range(5):
    move(i)
"""
    )
    assert zero_to_four["ok"] is True
    assert zero_to_four["final"]["position"] == 10  # 0+1+2+3+4

    one_to_five = trace_program(
        """for i in range(1, 6):
    move(i)
"""
    )
    assert one_to_five["ok"] is True
    assert one_to_five["final"]["position"] == 15  # 1+2+3+4+5


def test_variables_carry_between_statements():
    result = trace_program(
        """step = 2
total = 0
for i in range(3):
    move(step)
    total = total + step
print(total)
"""
    )
    assert result["ok"] is True, result["error"]
    assert result["final"]["position"] == 6
    assert result["final"]["variables"]["total"] == 6
    assert result["final"]["output"] == ["6"]


def test_step_trace_has_per_line_detail_and_snapshots():
    result = trace_program(ROVER_STARTER)
    assert result["ok"] is True
    assert result["steps"][0]["kind"] == "start"
    assign = next(s for s in result["steps"] if s["kind"] == "assign")
    assert assign["line"] == 2
    assert assign["variables"]["step"] == 1
    move = next(s for s in result["steps"] if s["kind"] == "move")
    assert move["line"] == 5
    assert move["position"] == 1
    assert move["iteration"] == 0
    print_event = next(s for s in result["steps"] if s["kind"] == "print")
    assert print_event["output_line"] == "1"
    assert print_event["line"] >= 7


def test_negative_move_moves_backwards():
    result = trace_program(
        """move(2)
move(-2)
"""
    )
    assert result["ok"] is True
    assert result["final"]["position"] == 0


def test_deterministic_across_runs():
    assert trace_program(ROVER_STARTER) == trace_program(ROVER_STARTER)


# --- the bounded interpreter: over-limit / invalid inputs ───────────────────


def test_oversized_source_is_rejected_before_processing():
    with pytest.raises(LabError) as exc:
        validate_source("step = 1\n" * 5000)
    assert "too long" in str(exc.value).lower()


def test_syntax_error_reports_line():
    with pytest.raises(LabError) as exc:
        validate_source(
            """for i in range(5):
    move(step)
    )
"""
        )
    assert exc.value.line is not None


def test_disallowed_statement_is_rejected_with_line():
    with pytest.raises(LabError) as exc:
        validate_source(
            """if step == 1:
    move(1)
"""
        )
    assert exc.value.line is not None


def test_nested_for_inside_for_is_rejected():
    with pytest.raises(LabError):
        validate_source(
            """for i in range(5):
    for j in range(5):
        move(1)
"""
        )


def test_import_and_dunder_are_rejected():
    with pytest.raises(LabError):
        validate_source(
            """import os
"""
        )
    result = trace_program(
        """print(1)
print(__import__('os'))
"""
    )
    assert result["ok"] is False


def test_while_loop_is_rejected():
    result = trace_program(
        """while True:
    pass
"""
    )
    assert result["ok"] is False


def test_range_above_bound_is_rejected_at_runtime_with_line():
    result = trace_program(
        """for i in range(99999):
    move(1)
"""
    )
    assert result["ok"] is False
    assert "iteration" in result["error"]["message"].lower()
    assert result["error"]["line"] is not None


def test_integer_magnitude_is_bounded():
    result = trace_program(
        """step = 99999999
move(step)
"""
    )
    assert result["ok"] is False
    result = trace_program(
        """step = 5000
total = step * step
print(total)
"""
    )
    assert result["ok"] is False


def test_output_lines_are_bounded():
    statements = "\n".join(f"print({i})" for i in range(30))
    result = trace_program(statements)
    assert result["ok"] is False
    assert "output" in result["error"]["message"].lower()


def test_trace_events_are_bounded():
    body = "\n".join(f"    print({i})" for i in range(2))
    source = "for i in range(25):\n" + body
    result = trace_program(source)
    if result["ok"]:
        assert len(result["steps"]) <= MAX_TRACE_EVENTS


def test_assignment_to_reserved_name_is_rejected():
    with pytest.raises(LabError):
        validate_source(
            """print = 1
"""
        )
    with pytest.raises(LabError):
        validate_source(
            """move = 1
"""
        )


def test_undefined_name_is_a_helpful_line_error():
    result = trace_program(
        """step = nope
"""
    )
    assert result["ok"] is False
    assert result["error"]["line"] is not None
    assert "nope" in result["error"]["message"]


def test_missing_colon_is_a_syntax_error():
    with pytest.raises(LabError):
        validate_source(
            """for i in range(5)
    move(1)
"""
        )


def test_empty_program_is_legal_and_harmless():
    result = trace_program("")
    assert result["ok"] is True
    assert result["final"]["position"] == 0
    assert result["final"]["output"] == []
    assert result["steps"] == []


# --- helper facts about limits ─────────────────────────────────────────────


def test_limits_are_meaningful_and_bounded():
    assert MAX_SOURCE_CHARS >= 500
    assert MAX_LOOP_ITERATIONS <= 50
    assert MAX_RANGE <= 100
    assert MAX_OUTPUT_LINES <= 30
    assert MAX_INT_MAGNITUDE <= 100_000
    assert MAX_TRACE_EVENTS >= 100
    assert MAX_VARIABLES <= 20


# --- API: serving + gating ───────────────────────────────────────────────────


def test_lab_page_serves_html_with_teaching_content(client):
    resp = client.get("/api/labs/python/sn.counting")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "<!doctype html>" in body.lower()
    assert "Rover trail" in body
    assert "move(" in body  # starter code is embedded for display
    assert "teaching subset" in body.lower()  # friendlier, accurate subset wording
    assert "move()" in body  # move() is documented as the lab's own command
    assert "0..4" in body or "i = 0" in body  # 0..4 vs 1..5 teaching point


def test_lab_page_has_no_inline_event_handlers(client):
    body = client.get("/api/labs/python/sn.counting").text
    assert "onclick=" not in body.lower()
    assert "onkeydown=" not in body.lower()
    assert "onsubmit=" not in body.lower()


def test_lab_assets_are_served_same_origin(client):
    for file in ("lab.css", "lab.js", "rover.js", "cargo.js"):
        resp = client.get(f"/api/labs/python/sn.counting/assets/{file}")
        assert resp.status_code == 200, file
    resp = client.get("/api/labs/python/sn.counting/assets/evil.js")
    assert resp.status_code == 404


def test_lab_assets_are_gated_by_prerequisite(client):
    resp = client.get("/api/labs/python/sn.equal_groups/assets/lab.js")
    assert resp.status_code == 403


def test_unknown_skill_page_is_404(client):
    assert client.get("/api/labs/python/nope").status_code == 404
    # assets route on an unknown skill must not leak assets either
    assert client.get("/api/labs/python/nope/assets/lab.js").status_code == 404


def test_pending_skill_page_is_403(client):
    resp = client.get("/api/labs/python/sn.unit-i.sets")
    assert resp.status_code == 403


def test_locked_cargo_page_is_403_and_run_is_403(client):
    assert client.get("/api/labs/python/sn.equal_groups").status_code == 403
    resp = client.post("/api/labs/python/sn.equal_groups/run", json={"source": ROVER_STARTER})
    assert resp.status_code == 403


def test_unlocked_cargo_page_and_run_are_200(mastery_client, store, clock):
    _grant_mastery(mastery_client, store, clock)
    page = mastery_client.get("/api/labs/python/sn.equal_groups")
    assert page.status_code == 200
    assert "Cargo rows" in page.text
    resp = mastery_client.post("/api/labs/python/sn.equal_groups/run", json={"source": ROVER_STARTER})
    assert resp.status_code == 200, resp.text


def test_run_endpoint_contract_and_trace(client):
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": ROVER_STARTER})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["final"]["position"] == 5
    assert body["final"]["iterations"] == 5
    assert body["final"]["output"] == ["1", "4"]
    assert body["slug"] == "rover"
    assert body["limits"]["max_range"] <= 100
    assert len(body["steps"]) > 0


def test_run_endpoint_reports_bad_code_as_recoverable_error(client):
    resp = client.post(
        "/api/labs/python/sn.counting/run",
        json={"source": "for i in range(5):\n    move(nope)"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["line"] is not None
    assert body["error"]["message"]


def test_run_endpoint_handles_oversized_source_cleanly(client):
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": "x = 1\n" * 5000})
    assert resp.status_code == 200
    assert resp.json()["ok"] is False


def test_run_endpoint_handles_empty_source_as_legal_noop(client):
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": ""})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_run_endpoint_requires_source_field_type(client):
    resp = client.post("/api/labs/python/sn.counting/run", json={})
    assert resp.status_code == 422
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": 42})
    assert resp.status_code == 422


def test_run_endpoint_never_evaluates_python(client):
    resp = client.post(
        "/api/labs/python/sn.counting/run",
        json={"source": "print(__import__('os').environ)\n"},
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is False


def test_run_endpoint_is_read_only_against_the_store(client, db_path):
    store = client.app.state.store
    conn = sqlite3.connect(db_path)
    try:
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("attempts", "checkpoints", "checkpoint_questions", "review_schedules")
        }
    finally:
        conn.close()
    resp = client.post("/api/labs/python/sn.counting/run", json={"source": ROVER_STARTER})
    assert resp.status_code == 200
    conn = sqlite3.connect(db_path)
    try:
        after = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in counts}
    finally:
        conn.close()
    assert after == counts
    assert store.mastered("sn.counting") is False


def test_html_page_has_no_external_resources(client):
    body = client.get("/api/labs/python/sn.counting").text
    for src in re.findall(r'(?:src|href)="([^"]+)"', body):
        if src.startswith("#"):
            continue
        assert not src.startswith("http"), src
        assert not src.startswith("//"), src
    assert "https://" not in body


def test_cargo_page_explains_equal_groups(mastery_client, store, clock):
    _grant_mastery(mastery_client, store, clock)
    body = mastery_client.get("/api/labs/python/sn.equal_groups").text
    assert "Cargo rows" in body
    assert "repeated addition" in body.lower()
    assert "multiplication" in body.lower()
# --- PYLAB-01 focused teaching regressions (signed moves + zero iterations) ──
#
# Focused teaching regressions for the rover page copy: signed moves add to the
# net displacement (the final position), never to a total distance; and a
# zero-iteration starter leaves print(i) pointing at an unassigned loop
# variable. These pin the exact claims the lab page and the docs make.

ROVER_ZERO_ITERATION_EXAMPLE = """step = 2

for i in range(0):
    move(step)

print(step)
"""


def test_zero_iteration_example_is_runnable_and_reports_zero():
    result = trace_program(ROVER_ZERO_ITERATION_EXAMPLE)
    assert result["ok"] is True, result["error"]
    assert result["final"]["iterations"] == 0
    assert result["final"]["position"] == 0
    assert result["final"]["output"] == ["2"]
    # no move events, no loop events — the loop body never ran
    assert [s for s in result["steps"] if s["kind"] == "move"] == []
    assert [s for s in result["steps"] if s["kind"] == "loop"] == []


def test_zero_iteration_example_statements_after_loop_still_run_once():
    # print(step) — a statement AFTER the loop — still runs even when the loop is empty
    result = trace_program(ROVER_ZERO_ITERATION_EXAMPLE)
    prints = [s for s in result["steps"] if s["kind"] == "print"]
    assert len(prints) == 1
    assert prints[0]["output_line"] == "2"


def test_zero_iteration_starter_leaves_loop_variable_unassigned():
    # range(0) in the starter shape: the loop body never runs, statements after
    # the loop still run once, and print(i) stops the program honestly.
    result = trace_program(
        """step = 1

for i in range(0):
    move(step)

print(step)
print(i)
"""
    )
    assert result["ok"] is False
    assert "undefined variable" in result["error"]["message"]
    assert "'i'" in result["error"]["message"]
    # print(step) still ran before the failure — statements after the loop run once
    assert result["final"]["output"] == ["1"]


def test_signed_moves_net_displacement_not_total_distance():
    result = trace_program(
        """move(3)
move(-1)
"""
    )
    assert result["ok"] is True, result["error"]
    # +3 then -1 ends at the NET displacement +2
    assert result["final"]["position"] == 2
    moves = [s for s in result["steps"] if s["kind"] == "move"]
    assert [s["move_delta"] for s in moves] == [3, -1]
    # total distance travelled is 4 — the final position does NOT claim it
    assert sum(abs(s["move_delta"]) for s in moves) == 4


def test_signed_moves_left_then_right_are_net_not_distance():
    result = trace_program(
        """move(-2)
move(5)
"""
    )
    assert result["ok"] is True, result["error"]
    assert result["final"]["position"] == 3
    assert sum(abs(s["move_delta"]) for s in result["steps"] if s["kind"] == "move") == 7


def test_rover_page_teaches_signed_moves_and_zero_iterations(client):
    body = client.get("/api/labs/python/sn.counting").text
    # signed moves: net displacement, not distance; positive right, negative left
    assert "net displacement" in body
    assert "right" in body.lower() and "left" in body.lower()
    # signed-move example shown (distance 4 vs position +2)
    assert "move(3)" in body
    assert "move(-1)" in body
    # zero iterations: guidance to remove print(i) / a runnable example is shown
    assert "range(0)" in body
    assert "undefined variable" in body
    assert "print(step)" in body


def test_rover_page_zero_iteration_example_runs_as_shown(client):
    body = client.get("/api/labs/python/sn.counting").text
    m = re.search(r"<pre[^>]*><code>(.*?)</code></pre>", body, re.DOTALL)
    assert m is not None, "zero-iteration example not found in the page"
    example = m.group(1)
    example = example.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    # the exact example shown on the page must run cleanly
    result = trace_program(example)
    assert result["ok"] is True, result["error"]
    assert result["final"]["iterations"] == 0
    assert result["final"]["position"] == 0
    assert result["final"]["output"] == ["2"]
