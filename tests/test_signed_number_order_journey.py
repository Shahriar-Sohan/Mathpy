"""FOUND-03L: signed-number-order API acceptance journey from gate to mastery.

The default graph (v4) activates ``sn.signed_number_order`` after
``sn.place_value``. This single integrated contract proves, over public routes
against a disposable SQLite store:

* GET skill (lesson), POST practice and POST checkpoint answer 403 — the
  skill is known (never 404) but locked until its prerequisite chain is
  mastered;
* counting, equal groups, fractions and place value are mastered through the
  actual server checkpoint + later-UTC-day confirmation flow;
* the lesson DTO returns the exact authored number line bounded
  ``-8``..``2`` with points ``[-7, -2]``, and the worked example's exact
  answer ``"-7"``;
* a fresh practice DTO never carries the lesson's ``number_line``; its prompt
  prints both readings, so the exact smaller signed integer is derived
  independently from the question and verified against the private store;
  practice does not grant mastery;
* revealing the full three-hint progression persists the assisted state
  (``assistance="hint"``, level 3) and submitting the exact answer still never
  grants mastery;
* the checkpoint serves ten unique prompts with one position-0 launch-site
  application item; an exact pass never masters and a same-day confirmation is
  refused with 409;
* the next UTC day serves a fresh confirmation whose ten prompts are disjoint
  from the first checkpoint; passing it grants mastery.

Private answer literals are read from the store only inside the local helpers
for test-seeded rows; every answer is graded through a public HTTP submission.
"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app

SKILL_ID = "sn.signed_number_order"
PLACE_VALUE_ID = "sn.place_value"
FRACTION_ID = "sn.fraction_parts"
EQUAL_GROUPS_ID = "sn.equal_groups"
COUNTER_ID = "sn.counting"

# The standard authored practice prompt prints both readings, so the expected
# smaller signed integer can be derived from the question alone — never from
# the private answer.
PRACTICE_PROMPT = re.compile(
    r"Two readings are shown: (?P<left>-?[0-9]+) and (?P<right>-?[0-9]+)\. "
    r"Which of the two readings is smaller\? "
    r"Give the smaller number as a signed integer \(including zero\)\."
)

PRIVATE_KEY_NAMES = {"answer_value", "seed", "answer", "parsed"}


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
    return tmp_path / "mathmentor.db"


@pytest.fixture()
def client(db_path, clock):
    app = create_app(db_path=db_path, clock=clock)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def store(client):
    return client.app.state.store


def _pass_checkpoint(client, store, start):
    """Submit every private answer verbatim; assert a passing checkpoint."""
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
    """Master one skill through the existing API (checkpoint + later confirmation)."""
    resp = client.post(f"/api/skills/{skill_id}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    result = _pass_checkpoint(client, store, start)
    next_day = (date.fromisoformat(result["submitted_date"]) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{skill_id}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    confirmation = resp.json()
    _pass_checkpoint(client, store, confirmation)
    resp = client.get(f"/api/skills/{skill_id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is True, resp.text


def _master_prerequisites(client, store, clock):
    _master_skill(client, store, clock, COUNTER_ID)
    _master_skill(client, store, clock, EQUAL_GROUPS_ID)
    _master_skill(client, store, clock, FRACTION_ID)
    _master_skill(client, store, clock, PLACE_VALUE_ID)


def _smaller_literal_from_prompt(prompt):
    """Derive the exact smaller signed integer from the public practice prompt."""
    match = PRACTICE_PROMPT.fullmatch(prompt)
    assert match is not None, prompt
    left = int(match.group("left"))
    right = int(match.group("right"))
    assert left != right
    return str(min(left, right))


def test_signed_number_order_gated_journey(client, store, clock):
    # --- known but locked behind sn.place_value: 403, never 404 ------------
    skill = store.skill(SKILL_ID)
    assert skill is not None, "default graph does not activate sn.signed_number_order"
    assert list(skill.prerequisites) == [PLACE_VALUE_ID]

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

    # --- lesson DTO: exact authored number line and worked answer ----------
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["prerequisites"] == [PLACE_VALUE_ID]
    assert view["eligible"] is True
    assert view["mastered"] is False
    lesson = view["lesson"]
    assert lesson is not None, "lesson missing"
    assert lesson["number_line"] == {
        "minimum": -8,
        "maximum": 2,
        "points": [-7, -2],
    }
    assert "Number line, read left to right: -8 at the far left" in lesson["visual"]
    example = view["worked_example"]
    assert example is not None, "worked example missing"
    assert example["answer"] == "-7"
    assert "-7" in example["prompt"]
    assert "-2" in example["prompt"]

    # --- fresh practice: no number_line, exact derived value verified ------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    assert attempt["kind"] == "signed_number_order"
    assert attempt["status"] == "in_progress"
    assert attempt["assistance"] == "none"
    keys = set(_recursive_keys(attempt))
    assert "number_line" not in keys
    assert PRIVATE_KEY_NAMES.isdisjoint(keys)
    exact = _smaller_literal_from_prompt(attempt["prompt"])
    private = store.get_attempt(attempt["attempt_id"])
    assert private is not None, "attempt missing from store"
    assert private["answer_value"] == exact
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": exact},
    )
    assert resp.status_code == 200, resp.text
    practice = resp.json()
    assert practice["correct"] is True, practice
    assert practice["verified"] is True, practice
    assert practice["graded"] is True, practice
    assert practice["parsed"] == exact, practice
    assert practice["mastered"] is False, practice
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- full hint progression + exact answer is still not mastery ---------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    hinted = resp.json()
    exact_hinted = _smaller_literal_from_prompt(hinted["prompt"])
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
        json={"answer": exact_hinted},
    )
    assert resp.status_code == 200, resp.text
    assisted = resp.json()
    assert assisted["correct"] is True, assisted
    assert assisted["verified"] is True, assisted
    assert assisted["assistance"] == "hint", assisted
    assert assisted["hint_level"] == 3, assisted
    assert assisted["mastered"] is False, assisted
    persisted = store.get_attempt(hinted["attempt_id"])
    assert persisted["status"] == "submitted"
    assert persisted["assistance"] == "hint"
    assert persisted["hint_level"] == 3
    assert persisted["verified"] == 1
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- checkpoint: 10 unique prompts, 1 position-0 application item ------
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    assert start["kind"] == "checkpoint"
    assert start["skill_id"] == SKILL_ID
    assert start["total"] == 10
    assert start["min_correct"] == 8
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(start)))
    prompts = [q["prompt"] for q in start["questions"]]
    assert len(prompts) == 10
    assert len(set(prompts)) == 10
    applications = [q for q in start["questions"] if q["application"]]
    assert len(applications) == 1
    assert applications[0]["position"] == 0
    assert "launch site" in applications[0]["prompt"]
    result = _pass_checkpoint(client, store, start)
    assert result["score"] == 10, result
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
    assert confirmation["kind"] == "confirmation"
    assert confirmation["skill_id"] == SKILL_ID
    assert confirmation["total"] == 10
    assert confirmation["checkpoint_id"] != start["checkpoint_id"]
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(confirmation)))
    fresh_prompts = [q["prompt"] for q in confirmation["questions"]]
    assert len(fresh_prompts) == 10
    assert len(set(fresh_prompts)) == 10
    assert set(fresh_prompts).isdisjoint(prompts)
    fresh_applications = [q for q in confirmation["questions"] if q["application"]]
    assert len(fresh_applications) == 1
    assert fresh_applications[0]["position"] == 0
    fresh = _pass_checkpoint(client, store, confirmation)
    assert fresh["score"] == 10, fresh
    assert fresh["mastered"] is True, fresh
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is True, resp.text
