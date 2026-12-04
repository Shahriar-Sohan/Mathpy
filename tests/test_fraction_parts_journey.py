"""FOUND-01G: RED end-to-end backend contract for the gated fraction journey.

Contract under test (future default-manifest activation of ``sn.fraction_parts``,
prerequisite ``sn.equal_groups``):

* GET skill / POST practice / POST checkpoint for ``sn.fraction_parts`` refuse
  with 403 before the prerequisites are mastered;
* counting and equal-groups are mastered through the existing API, with
  private keys read from the store only inside the local helpers/fixture,
  on a later UTC day per confirmation;
* GET lesson returns the authored 2/4 strip lesson plus its worked example;
* a fresh practice attempt proves equivalence by doubling the private answer's
  numerator and denominator (not from the public DTO), grades correct, and
  does NOT grant mastery;
* the fraction checkpoint serves 10 unique prompts / 1 application item, an
  exact pass is blocked same-day for confirmation, and advancing the UTC day
  allows a fresh confirmation to pass and grant mastery.

This test is intentionally RED today: the default graph does not activate
``sn.fraction_parts`` yet, so the skill is unknown (GET/POST return 404, not
the expected 403) and the first assertion fails. No code or manifest changes
are introduced by this file — only the test.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app

SKILL_ID = "sn.fraction_parts"
COUNTER_ID = "sn.counting"
EQUAL_GROUPS_ID = "sn.equal_groups"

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


def _doubled_equivalent_answer(store, attempt_id):
    """Double the private answer's numerator and denominator (private key only)."""
    private = store.get_attempt(attempt_id)
    assert private is not None and private.get("answer_value"), "attempt has no private answer"
    numerator, denominator = private["answer_value"].split("/")
    return f"{int(numerator) * 2}/{int(denominator) * 2}"


def test_fraction_parts_gated_journey(client, store, clock):
    # --- sealed before the prerequisites are mastered ────────────────────
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 403, resp.text
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 403, resp.text
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 403, resp.text

    # --- master counting then equal groups, one UTC day per confirmation ──
    _master_prerequisites(client, store, clock)

    # --- lesson and worked example come back with the 2/4 strip ───────────
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["prerequisites"] == [EQUAL_GROUPS_ID]
    assert view["eligible"] is True
    assert view["mastered"] is False
    lesson = view["lesson"]
    assert lesson is not None, "lesson missing"
    assert lesson["fraction_strip"] == {"numerator": 2, "denominator": 4}
    assert lesson["visual"] == "One strip: 4 equal parts, 2 shaded."
    assert any("2 of 4 equal parts is 2/4" in step for step in lesson["steps"])
    assert lesson["why"]
    example = view["worked_example"]
    assert example is not None, "worked example missing"
    assert example["title"] == "Example: grouping equal pairs"
    assert "split into 4 equal sections" in example["prompt"]
    assert "2 of those sections are shaded" in example["prompt"]
    assert example["answer"] == "2/4"

    # --- fresh practice: doubled equivalence accepted, practice never masters
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    # the public DTO must never carry private keys
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(attempt)))
    equivalent = _doubled_equivalent_answer(store, attempt["attempt_id"])
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": equivalent},
    )
    assert resp.status_code == 200, resp.text
    practice = resp.json()
    assert practice["correct"] is True, practice
    assert practice["verified"] is True, practice
    assert practice["mastered"] is False, practice
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.json()["mastered"] is False

    # --- 10 unique prompts, 1 application item, exact pass ────────────────
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint")
    assert resp.status_code == 200, resp.text
    start = resp.json()
    assert start["kind"] == "checkpoint"
    assert start["total"] == 10
    assert start["min_correct"] == 8
    # the public checkpoint view must never carry private keys
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(start)))
    prompts = [q["prompt"] for q in start["questions"]]
    assert len(prompts) == 10
    assert len(set(prompts)) == 10
    applications = [q for q in start["questions"] if q["application"]]
    assert len(applications) == 1
    assert applications[0]["position"] == 0
    result = _pass_checkpoint(client, store, start)
    assert result["score"] == 10, result
    assert result["mastered"] is False, "single checkpoint pass never grants mastery"
    passed_date = result["submitted_date"]

    # --- same-day confirmation is refused ────────────────────────────────
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 409, resp.text

    # --- next UTC day: fresh confirmation passes and grants mastery ───────
    next_day = (date.fromisoformat(passed_date) + timedelta(days=1)).isoformat()
    clock.set(f"{next_day}T08:00:00Z")
    resp = client.post(f"/api/skills/{SKILL_ID}/checkpoint/confirmation")
    assert resp.status_code == 200, resp.text
    confirmation = resp.json()
    assert confirmation["kind"] == "confirmation"
    assert confirmation["checkpoint_id"] != start["checkpoint_id"]
    fresh = _pass_checkpoint(client, store, confirmation)
    assert fresh["mastered"] is True, fresh
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.json()["mastered"] is True
