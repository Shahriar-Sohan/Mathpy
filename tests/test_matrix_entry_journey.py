"""CBSE12-MAT-01L: mounted matrix-entry API journey from gate to mastery.

The default graph activates ``sn.unit-ii.matrix-entry`` after
``sn.signed_number_order``. Against a fresh disposable :class:`Store` and a
fake UTC clock, this single integrated contract proves over public routes:

* GET skill (lesson), POST practice and POST checkpoint answer 403 — the
  skill is known (never 404) but locked until ``sn.signed_number_order`` is
  mastered;
* counting, equal groups, fractions, place value and signed-number ordering
  are mastered through the actual server checkpoint + later-UTC-day
  confirmation flow;
* the lesson DTO returns the exact authored 2 x 3 matrix
  ``[[4, -2, 7], [0, 5, -3]]`` with target row 2, column 3, and the worked
  example's exact answer ``"-3"``;
* a fresh practice DTO never carries the lesson's ``matrix_table`` or any
  private answer/seed key; its prompt prints every row and the selected
  position, so the exact integer answer is derived from those printed rows
  alone — the private store row is consulted only as a cross-check — and
  practice never grants mastery;
* the full three-hint progression stays method-only and assisted
  (``assistance="hint"``, level 3) and still never grants mastery;
* the first checkpoint proves the position-0 application item is required:
  nine ordinary answers plus a wrong application score 9 but fail; a fresh
  checkpoint passes all ten with prompt-derived answers and still does not
  master;
* a same-day confirmation is refused with 409;
* the next UTC day serves a fresh confirmation whose ten prompts are disjoint
  from the passing checkpoint; robot height-map transfer and image-filter
  confirmation prompts both grade exactly, and passing grants mastery.

Private answer literals are read from the store only inside the local helper
for prerequisite-skill rows, and only to submit them through the public
route; every matrix-entry answer is derived from its public prompt.
"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.store import Store

SKILL_ID = "sn.unit-ii.matrix-entry"
SIGNED_NUMBER_ID = "sn.signed_number_order"
PLACE_VALUE_ID = "sn.place_value"
FRACTION_ID = "sn.fraction_parts"
EQUAL_GROUPS_ID = "sn.equal_groups"
COUNTER_ID = "sn.counting"

# Every matrix-entry prompt names its dimensions, prints each labelled row,
# and asks for one one-based row-then-column position. The answer is the
# printed entry at that position — never a private stored literal.
DIMENSIONS_RE = re.compile(r"has (?P<rows>[0-9]+) rows and (?P<columns>[0-9]+) columns")
ROW_RE = re.compile(r"Row (?P<row>[0-9]+): \[(?P<values>[^\]]*)\]")
POSITION_RE = re.compile(r"row (?P<row>[0-9]+), column (?P<column>[0-9]+)\?")

PRIVATE_KEY_NAMES = {"answer_value", "seed", "answer", "parsed", "matrix_table"}
PUBLIC_QUESTION_KEYS = {"position", "kind", "prompt", "application"}


class FakeClock:
    def __init__(self, iso):
        self._iso = iso

    def __call__(self):
        return self._iso

    def set(self, iso):
        self._iso = iso


def _recursive_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _recursive_keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from _recursive_keys(value)


@pytest.fixture()
def clock():
    return FakeClock("2026-12-02T09:00:00Z")


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "mathmentor.db"
    assert not path.exists(), "journey requires a fresh disposable database"
    yield path
    # Explicit still-open-file disposal; the test client is closed first.
    for candidate in (
        path,
        path.with_name(f"{path.name}-wal"),
        path.with_name(f"{path.name}-shm"),
    ):
        if candidate.exists():
            candidate.unlink()


@pytest.fixture()
def store(db_path, clock):
    """A real Store on the disposable database and the injected UTC clock."""
    return Store(db_path=db_path, clock=clock)


@pytest.fixture()
def client(store, db_path, clock):
    app = create_app(db_path=db_path, graph=store.graph, clock=clock)
    with TestClient(app) as c:
        yield c


def _pass_private_checkpoint(client, store, start):
    """Master a prerequisite by submitting its private answer literals."""
    keys = store.checkpoint_private(start["checkpoint_id"])
    assert keys, "checkpoint has no private questions"
    answers = [q["answer_value"] for q in keys]
    resp = client.post(
        f"/api/checkpoints/{start['checkpoint_id']}/submit",
        json={"answers": answers},
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["passed"] is True, result
    return result


def _master_skill(client, store, clock, skill_id):
    """Master one skill through the public checkpoint + later confirmation."""
    resp = client.post(f"/api/skills/{skill_id}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    result = _pass_private_checkpoint(client, store, start)
    next_day = (date.fromisoformat(result["submitted_date"]) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{skill_id}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    confirmation = resp.json()
    _pass_private_checkpoint(client, store, confirmation)
    resp = client.get(f"/api/skills/{skill_id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is True, resp.text


def _master_prerequisites(client, store, clock):
    _master_skill(client, store, clock, COUNTER_ID)
    _master_skill(client, store, clock, EQUAL_GROUPS_ID)
    _master_skill(client, store, clock, FRACTION_ID)
    _master_skill(client, store, clock, PLACE_VALUE_ID)
    _master_skill(client, store, clock, SIGNED_NUMBER_ID)


def _printed_matrix(prompt):
    """Dimensions, printed rows and selected one-based position from a prompt."""
    dimensions = DIMENSIONS_RE.search(prompt)
    assert dimensions is not None, prompt
    rows = [
        tuple(int(value) for value in match.group("values").split(","))
        for match in ROW_RE.finditer(prompt)
    ]
    row_count = int(dimensions.group("rows"))
    column_count = int(dimensions.group("columns"))
    assert (row_count, column_count) in {(2, 2), (2, 3), (3, 2), (3, 3)}, prompt
    assert len(rows) == row_count, prompt
    assert all(len(values) == column_count for values in rows), prompt
    assert all(-9 <= value <= 9 for values in rows for value in values), prompt

    position = POSITION_RE.search(prompt)
    assert position is not None, prompt
    row = int(position.group("row"))
    column = int(position.group("column"))
    assert 1 <= row <= row_count, prompt
    assert 1 <= column <= column_count, prompt
    return rows, row, column


def _answer_from_prompt(prompt):
    """The exact integer at the position the public prompt itself names."""
    rows, row, column = _printed_matrix(prompt)
    return str(rows[row - 1][column - 1])


def _assert_public_checkpoint(start, *, kind):
    """Public checkpoint DTO: exact shape, ten unique prompts, one application."""
    assert start["kind"] == kind
    assert start["skill_id"] == SKILL_ID
    assert start["status"] == "in_progress"
    assert start["total"] == 10
    assert start["min_correct"] == 8
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(start)))
    questions = start["questions"]
    assert [q["position"] for q in questions] == list(range(10))
    for question in questions:
        assert set(question) == PUBLIC_QUESTION_KEYS
        assert question["kind"] == "matrix_entry"
        assert isinstance(question["application"], bool)
        assert question["prompt"]
    prompts = [q["prompt"] for q in questions]
    assert len(set(prompts)) == 10
    assert [q["application"] for q in questions] == [True] + [False] * 9
    return prompts


def test_matrix_entry_gated_journey(client, store, clock):
    # --- known but locked behind sn.signed_number_order: 403, never 404 ----
    skill = store.skill(SKILL_ID)
    assert skill is not None, "default graph does not activate sn.unit-ii.matrix-entry"
    assert list(skill.prerequisites) == [SIGNED_NUMBER_ID]

    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 403, resp.text
    assert "locked" in resp.json()["detail"], resp.text
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 403, resp.text
    assert "locked" in resp.json()["detail"], resp.text
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 403, resp.text
    assert "locked" in resp.json()["detail"], resp.text

    # --- master the real prerequisite chain, one UTC day per confirmation --
    _master_prerequisites(client, store, clock)

    # --- lesson DTO: exact authored 2 x 3 table and worked answer ----------
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["prerequisites"] == [SIGNED_NUMBER_ID]
    assert view["eligible"] is True
    assert view["mastered"] is False
    assert view["exercise_family"] == "matrix_entry"
    lesson = view["lesson"]
    assert lesson is not None, "lesson missing"
    assert lesson["title"] == "Reading matrix entries"
    table = lesson["matrix_table"]
    assert table == {
        "entries": [[4, -2, 7], [0, 5, -3]],
        "target_row": 2,
        "target_column": 3,
    }
    entries = table["entries"]
    assert (len(entries), len(entries[0])) == (2, 3), table
    assert "2 rows and 3 columns" in lesson["visual"]
    assert entries[table["target_row"] - 1][table["target_column"] - 1] == -3
    example = view["worked_example"]
    assert example is not None, "worked example missing"
    assert example["answer"] == "-3"
    assert "2 × 3" in example["prompt"]
    assert "row 2, column 3" in example["prompt"]

    # --- fresh practice: prompt-derived integer, no table/private key ------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    assert attempt["kind"] == "matrix_entry"
    assert attempt["status"] == "in_progress"
    assert attempt["assistance"] == "none"
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(attempt)))
    expected = _answer_from_prompt(attempt["prompt"])
    private = store.get_attempt(attempt["attempt_id"])
    assert private is not None, "attempt missing from store"
    assert private["answer_value"] == expected, "prompt-derived answer disagrees with store"
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": expected},
    )
    assert resp.status_code == 200, resp.text
    practice = resp.json()
    assert practice["correct"] is True, practice
    assert practice["verified"] is True, practice
    assert practice["graded"] is True, practice
    assert practice["parsed"] == expected, practice
    assert practice["mastered"] is False, practice
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- full hint progression + derived answer is still not mastery -------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    hinted = resp.json()
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(hinted)))
    hinted_answer = _answer_from_prompt(hinted["prompt"])
    revealed = []
    for expected_level in (1, 2, 3):
        resp = client.post(f"/api/attempts/{hinted['attempt_id']}/hint")
        assert resp.status_code == 200, resp.text
        hint = resp.json()
        assert hint["level"] == expected_level, hint
        assert hint["assistance"] == "hint", hint
        assert hint["hint"], hint
        assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(hint)))
        revealed.append(hint["hint"])
    assert len(set(revealed)) == 3, "hint progression must be distinct"
    persisted_hint = store.get_attempt(hinted["attempt_id"])
    assert persisted_hint["hint_level"] == 3
    assert persisted_hint["assistance"] == "hint"
    resp = client.post(
        f"/api/attempts/{hinted['attempt_id']}/submit",
        json={"answer": hinted_answer},
    )
    assert resp.status_code == 200, resp.text
    assisted = resp.json()
    assert assisted["correct"] is True, assisted
    assert assisted["verified"] is True, assisted
    assert assisted["assistance"] == "hint", assisted
    assert assisted["hint_level"] == 3, assisted
    assert assisted["mastered"] is False, assisted
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- first checkpoint: the application item is required ---------------
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    probe = resp.json()
    _assert_public_checkpoint(probe, kind="checkpoint")
    probe_answers = [_answer_from_prompt(q["prompt"]) for q in probe["questions"]]
    probe_answers[0] = str(int(probe_answers[0]) + 1)  # wrong application item
    resp = client.post(
        f"/api/checkpoints/{probe['checkpoint_id']}/submit",
        json={"answers": probe_answers},
    )
    assert resp.status_code == 200, resp.text
    probe_result = resp.json()
    assert probe_result["score"] == 9, probe_result
    assert probe_result["application_correct"] is False, probe_result
    assert probe_result["passed"] is False, "application item is required for a pass"
    assert probe_result["mastered"] is False, probe_result
    assert probe_result["per_question"][0]["correct"] is False, probe_result
    assert all(p["correct"] for p in probe_result["per_question"][1:]), probe_result
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- a fresh checkpoint passes all ten and still does not master -------
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    prompts = _assert_public_checkpoint(start, kind="checkpoint")
    assert start["checkpoint_id"] != probe["checkpoint_id"]
    resp = client.post(
        f"/api/checkpoints/{start['checkpoint_id']}/submit",
        json={"answers": [_answer_from_prompt(q["prompt"]) for q in start["questions"]]},
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["score"] == 10, result
    assert result["application_correct"] is True, result
    assert result["passed"] is True, result
    assert result["mastered"] is False, "single checkpoint pass never grants mastery"
    passed_date = result["submitted_date"]

    # --- same-day confirmation is refused ----------------------------------
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 409, resp.text
    assert "later UTC date" in resp.json()["detail"], resp.text

    # --- next UTC day: fresh disjoint prompts pass and grant mastery -------
    next_day = (date.fromisoformat(passed_date) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    confirmation = resp.json()
    fresh_prompts = _assert_public_checkpoint(confirmation, kind="confirmation")
    assert confirmation["checkpoint_id"] != start["checkpoint_id"]
    assert len(set(fresh_prompts)) == 10
    assert set(fresh_prompts).isdisjoint(prompts)
    application = confirmation["questions"][0]
    assert "robot's height-map grid" in application["prompt"]
    assert "signed height offsets" in application["prompt"]
    assert "image filter" not in application["prompt"]
    for question in confirmation["questions"][1:]:
        assert "image filter" in question["prompt"], question["prompt"]
        assert "signed brightness adjustments" in question["prompt"], question["prompt"]
        assert "robot's height-map grid" not in question["prompt"], question["prompt"]
    resp = client.post(
        f"/api/checkpoints/{confirmation['checkpoint_id']}/submit",
        json={
            "answers": [
                _answer_from_prompt(q["prompt"]) for q in confirmation["questions"]
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    fresh = resp.json()
    assert fresh["score"] == 10, fresh
    assert fresh["application_correct"] is True, fresh
    assert fresh["passed"] is True, fresh
    assert fresh["mastered"] is True, fresh
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is True, resp.text
