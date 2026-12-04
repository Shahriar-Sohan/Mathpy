"""CBSE12-MAT-02P: mounted matrix-transpose API journey from gate to mastery.

The default graph v7 activates ``sn.unit-ii.matrix-transpose`` after
``sn.unit-ii.matrix-entry``. Against a fresh disposable :class:`Store` and a
fake UTC clock, this single integrated contract proves over public routes:

* GET skill (lesson), POST practice and POST checkpoint answer 403 — the
  skill is known (never 404) but locked until ``sn.unit-ii.matrix-entry`` is
  mastered;
* counting, equal groups, fractions, place value, signed-number ordering and
  matrix entry are mastered through the actual server checkpoint + later-UTC-day
  confirmation flow, with private literals read from the store only inside the
  local helper and only to submit them through the public route;
* the lesson DTO returns the exact authored transpose pair
  ``original [[2, -1, 4], [0, 3, -2]]`` / ``transposed [[2, 0], [-1, 3], [4, -2]]``,
  the exact worked answer ``"2, 0; -1, 3; 4, -2"`` and no private answer/seed;
* a fresh practice DTO never carries the lesson's ``transpose_visual`` or any
  private answer/seed key; its prompt prints every row and the dimensions, so
  the exact transpose is derived from the printed rows alone (stdlib regex/split,
  no eval), and the equivalent ``n/1`` fraction spelling is submitted while
  staying within the bounded literal cap — the private store row is consulted
  only as a cross-check — and practice never grants mastery;
* wrong orientation (the displayed untransposed matrix) grades incorrect but is
  still graded, and malformed input is unverified with no credit;
* the first checkpoint proves the full ten-question prompt-derived pass scores
  10, and a same-UTC-day confirmation is refused with 409; the next UTC day
  serves a fresh confirmation whose ten prompts are disjoint from the passing
  checkpoint, and passing it grants mastery.

Private answer literals are read from the store only inside the local helper
for prerequisite-skill rows, and only to submit them through the public route;
every matrix-transpose answer is derived from its public prompt.
"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app
from mathmentor.matrix_literal import MAX_RAW_CHARS
from mathmentor.store import Store

SKILL_ID = "sn.unit-ii.matrix-transpose"
MATRIX_ENTRY_ID = "sn.unit-ii.matrix-entry"
SIGNED_NUMBER_ID = "sn.signed_number_order"
PLACE_VALUE_ID = "sn.place_value"
FRACTION_ID = "sn.fraction_parts"
EQUAL_GROUPS_ID = "sn.equal_groups"
COUNTER_ID = "sn.counting"

# Dimensions and per-row labels are the only numeric structure the prompts
# share (standard, robot-transfer and delivery-route-confirmation wordings).
# Values are integers only, so a non-greedy match to the row terminator is
# unambiguous.
DIMENSIONS_RE = re.compile(r"has (?P<rows>[0-9]+) rows and (?P<columns>[0-9]+) columns")
ROW_RE = re.compile(r"Row (?P<row>[0-9]+): (?P<values>[-0-9, ]+?)\.")

PRIVATE_KEY_NAMES = {
    "answer_value", "seed", "answer", "parsed",
    "transpose_visual", "matrix_table", "original", "transposed", "entries",
}
PUBLIC_QUESTION_KEYS = {"position", "kind", "prompt", "application"}

ORIGINAL_PAIR = [[2, -1, 4], [0, 3, -2]]
TRANSPOSED_PAIR = [[2, 0], [-1, 3], [4, -2]]
WORKED_ANSWER = "2, 0; -1, 3; 4, -2"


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
    _master_skill(client, store, clock, MATRIX_ENTRY_ID)


def _printed_matrix(prompt):
    """Dimensions and every printed row from a public prompt, in order."""
    dimensions = DIMENSIONS_RE.search(prompt)
    assert dimensions is not None, prompt
    rows = [
        tuple(int(value) for value in match.group("values").split(", "))
        for match in ROW_RE.finditer(prompt)
    ]
    row_count = int(dimensions.group("rows"))
    column_count = int(dimensions.group("columns"))
    assert (row_count, column_count) in {(2, 2), (2, 3), (3, 2), (3, 3)}, prompt
    assert len(rows) == row_count, prompt
    assert all(len(values) == column_count for values in rows), prompt
    assert all(-9 <= value <= 9 for values in rows for value in values), prompt
    return rows


def _transpose(rows):
    """Swap row and column labels independently of the authored content."""
    columns = len(rows[0])
    return [tuple(row[column] for row in rows) for column in range(columns)]


def _canonical_literal(rows):
    return "; ".join(", ".join(str(value) for value in row) for row in rows)


def _equivalent_fraction_literal(rows):
    return "; ".join(", ".join(f"{value}/1" for value in row) for row in rows)


def _derived_transpose_literal(prompt):
    return _canonical_literal(_transpose(_printed_matrix(prompt)))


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
        assert question["kind"] == "matrix_transpose"
        assert isinstance(question["application"], bool)
        assert question["prompt"]
    prompts = [q["prompt"] for q in questions]
    assert len(set(prompts)) == 10
    assert [q["application"] for q in questions] == [True] + [False] * 9
    return prompts


def test_matrix_transpose_gated_journey(client, store, clock):
    # --- known but locked behind sn.unit-ii.matrix-entry: 403, never 404 ----
    assert store.graph.version == 7, "journey must exercise the real graph v7"
    skill = store.skill(SKILL_ID)
    assert skill is not None, "default graph does not activate sn.unit-ii.matrix-transpose"
    assert list(skill.prerequisites) == [MATRIX_ENTRY_ID]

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

    # --- lesson DTO: exact authored transpose pair and worked answer -------
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["prerequisites"] == [MATRIX_ENTRY_ID]
    assert view["eligible"] is True
    assert view["mastered"] is False
    assert view["exercise_family"] == "matrix_transpose"
    lesson = view["lesson"]
    assert lesson is not None, "lesson missing"
    assert set(lesson) == {"title", "visual", "steps", "why", "transpose_visual"}
    assert lesson["title"] == "Transposing a matrix"
    assert lesson["transpose_visual"] == {
        "original": ORIGINAL_PAIR,
        "transposed": TRANSPOSED_PAIR,
    }
    visual = lesson["visual"]
    for marker in (
        "2 rows by 3 columns",
        "3 rows by 2 columns",
        "[[2, -1, 4], [0, 3, -2]]",
        "[[2, 0], [-1, 3], [4, -2]]",
    ):
        assert marker in visual, visual
    example = view["worked_example"]
    assert example is not None, "worked example missing"
    assert set(example) == {"title", "prompt", "steps", "answer"}
    assert example["answer"] == WORKED_ANSWER
    assert "[[2, -1, 4], [0, 3, -2]]" in example["prompt"]
    assert "2 rows and 3 columns" in example["prompt"]

    # --- fresh practice: equivalent fractions derived from printed rows -----
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    assert attempt["kind"] == "matrix_transpose"
    assert attempt["status"] == "in_progress"
    assert attempt["assistance"] == "none"
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(attempt)))
    assert "transpose_visual" not in set(_recursive_keys(attempt))
    rows = _printed_matrix(attempt["prompt"])
    transpose = _transpose(rows)
    literal = _equivalent_fraction_literal(transpose)
    assert len(literal) <= MAX_RAW_CHARS, literal
    private = store.get_attempt(attempt["attempt_id"])
    assert private is not None, "attempt missing from store"
    assert private["answer_value"] == _canonical_literal(transpose), (
        "prompt-derived transpose disagrees with the private store row"
    )
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": literal},
    )
    assert resp.status_code == 200, resp.text
    practice = resp.json()
    assert practice["correct"] is True, practice
    assert practice["verified"] is True, practice
    assert practice["graded"] is True, practice
    assert practice["parsed"] == _canonical_literal(transpose), practice
    assert practice["mastered"] is False, practice
    # persisted canonical matrix literal and no private/visual leakage;
    # ``parsed`` is the one intentionally public grading field
    persisted = store.get_attempt(attempt["attempt_id"])
    assert persisted is not None
    assert persisted["parsed"] == _canonical_literal(transpose), persisted
    assert set(_recursive_keys(practice)).isdisjoint(
        PRIVATE_KEY_NAMES - {"parsed"}
    ), set(_recursive_keys(practice))
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False, resp.text

    # --- fresh attempt: the untransposed displayed matrix is wrong orientation
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    wrong_orientation = resp.json()
    source_rows = _printed_matrix(wrong_orientation["prompt"])
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(wrong_orientation)))
    resp = client.post(
        f"/api/attempts/{wrong_orientation['attempt_id']}/submit",
        json={"answer": _canonical_literal(source_rows)},
    )
    assert resp.status_code == 200, resp.text
    wrong = resp.json()
    assert wrong["correct"] is False, wrong
    assert wrong["verified"] is False, wrong
    assert wrong["graded"] is True, wrong  # parseable wrong answer, still graded
    assert wrong["mastered"] is False, wrong

    # --- fresh attempt: malformed input is unverified with no credit --------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    malformed = resp.json()
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(malformed)))
    resp = client.post(
        f"/api/attempts/{malformed['attempt_id']}/submit",
        json={"answer": "not a matrix"},
    )
    assert resp.status_code == 200, resp.text
    unverified = resp.json()
    assert unverified["correct"] is False, unverified
    assert unverified["verified"] is False, unverified
    assert unverified["graded"] is False, unverified
    assert unverified["parsed"] is None, unverified
    assert unverified["mastered"] is False, unverified
    stored_malformed = store.get_attempt(malformed["attempt_id"])
    assert stored_malformed is not None
    assert stored_malformed["parsed"] is None, stored_malformed
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False, resp.text

    # --- first real checkpoint: ten independent prompt-derived answers -----
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    prompts = _assert_public_checkpoint(start, kind="checkpoint")
    application_prompt = start["questions"][0]["prompt"]
    assert "robot experiment" in application_prompt
    assert "delivery route" not in application_prompt
    resp = client.post(
        f"/api/checkpoints/{start['checkpoint_id']}/submit",
        json={"answers": [_derived_transpose_literal(q["prompt"]) for q in start["questions"]]},
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["score"] == 10, result
    assert result["application_correct"] is True, result
    assert result["passed"] is True, result
    assert result["mastered"] is False, "single checkpoint pass never grants mastery"

    # --- same-day confirmation is refused ----------------------------------
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 409, resp.text
    assert "later UTC date" in resp.json()["detail"], resp.text

    # --- next UTC day: fresh disjoint prompts pass and grant mastery -------
    next_day = (date.fromisoformat(result["submitted_date"]) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    confirmation = resp.json()
    fresh_prompts = _assert_public_checkpoint(confirmation, kind="confirmation")
    assert confirmation["checkpoint_id"] != start["checkpoint_id"]
    assert len(set(fresh_prompts)) == 10
    assert set(fresh_prompts).isdisjoint(prompts)
    application = confirmation["questions"][0]
    assert "robot experiment" in application["prompt"]
    assert "delivery route" not in application["prompt"]
    for question in confirmation["questions"][1:]:
        assert "delivery route" in question["prompt"], question["prompt"]
        assert "robot experiment" not in question["prompt"], question["prompt"]
    resp = client.post(
        f"/api/checkpoints/{confirmation['checkpoint_id']}/submit",
        json={
            "answers": [
                _derived_transpose_literal(q["prompt"]) for q in confirmation["questions"]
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
