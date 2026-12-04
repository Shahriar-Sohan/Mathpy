"""FOUND-04L: decimal-place-value API acceptance journey from gate to mastery.

``sn.decimal_place_value`` was first introduced in graph v5, after
``sn.signed_number_order``, and remains activated in the default graph. This
single integrated contract proves, over public routes against a disposable
SQLite store:

* GET skill (lesson), POST practice and POST checkpoint answer 403 — the
  skill is known (never 404) but locked until its prerequisite chain is
  mastered;
* counting, equal groups, fractions, place value and signed-number ordering
  are mastered through the actual server checkpoint + later-UTC-day
  confirmation flow;
* the lesson DTO returns the exact authored ten-by-ten grid fixed at 7/100 and
  the worked example's exact answer ``"0.07"``;
* a fresh practice DTO never carries the lesson's ``decimal_grid``; its public
  prompt names the fraction ``n/d``, so the exact value is derived
  independently with ``Fraction(n, d)`` and submitted as a reduced equivalent
  fraction — the shared exact-rational grader accepts it, and practice grants
  no mastery;
* revealing the full three-hint progression persists the assisted state
  (``assistance="hint"``, level 3) and submitting the derived exact decimal
  still never grants mastery;
* the checkpoint serves ten unique prompts with one position-0 battery-gauge
  application item; exact decimal answers pass it, and a single pass never
  grants mastery; a same-day confirmation is refused with 409;
* the next UTC day serves a fresh confirmation whose ten prompts are disjoint
  from the first checkpoint; exact decimals and reduced rationals both grade
  correctly there, and passing it grants mastery.

Private answer literals are read from the store only inside the local helper
for test-seeded prerequisite rows, and only to submit them through the public
route; the decimal skill's answers are always derived from its public prompts.
"""
import re
from datetime import date, timedelta
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app

SKILL_ID = "sn.decimal_place_value"
SIGNED_NUMBER_ID = "sn.signed_number_order"
PLACE_VALUE_ID = "sn.place_value"
FRACTION_ID = "sn.fraction_parts"
EQUAL_GROUPS_ID = "sn.equal_groups"
COUNTER_ID = "sn.counting"

# The standard authored practice prompt names the fraction and asks for the
# exact decimal, so the expected value can be derived from the question alone —
# never from the private answer.
PRACTICE_PROMPT = re.compile(
    r"Convert the fraction (?P<numerator>[0-9]+)/(?P<denominator>[0-9]+) to a decimal\. "
    r"Give the exact decimal\. An equivalent exact fraction is also accepted, "
    r"because the grader compares exact rational values\."
)

# Every checkpoint prompt (standard, battery-gauge transfer, robot-motion
# confirmation) names exactly one fraction n/d.
FRACTION_RE = re.compile(r"(?P<numerator>[0-9]+)/(?P<denominator>[0-9]+)")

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
    _master_skill(client, store, clock, SIGNED_NUMBER_ID)


def _fraction_from_prompt(prompt):
    """Derive the exact n/d named by a public decimal prompt."""
    matches = FRACTION_RE.findall(prompt)
    assert len(matches) == 1, prompt
    numerator, denominator = (int(part) for part in matches[0])
    assert denominator in (10, 100), prompt
    assert 1 <= numerator < denominator, prompt
    return numerator, denominator


def _decimal_literal(numerator, denominator):
    """Exact fixed-width decimal rendering, derived from the prompt only."""
    if denominator == 10:
        return f"0.{numerator}"
    assert denominator == 100
    return f"0.{numerator:02d}"


def _reduced_fraction(numerator, denominator):
    value = Fraction(numerator, denominator)
    return f"{value.numerator}/{value.denominator}"


def _derived_answers(questions, *, mixed):
    """Build answers from public prompts: exact decimals, or alternating rationals."""
    answers = []
    for question in questions:
        numerator, denominator = _fraction_from_prompt(question["prompt"])
        value = Fraction(numerator, denominator)
        if mixed and question["position"] % 2:
            answers.append(f"{value.numerator}/{value.denominator}")
        else:
            answers.append(_decimal_literal(numerator, denominator))
    return answers


def test_decimal_place_value_gated_journey(client, store, clock):
    # --- known but locked behind sn.signed_number_order: 403, never 404 ----
    skill = store.skill(SKILL_ID)
    assert skill is not None, "default graph does not activate sn.decimal_place_value"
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

    # --- lesson DTO: exact authored 7/100 grid and worked answer -----------
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["prerequisites"] == [SIGNED_NUMBER_ID]
    assert view["eligible"] is True
    assert view["mastered"] is False
    lesson = view["lesson"]
    assert lesson is not None, "lesson missing"
    assert lesson["decimal_grid"] == {"numerator": 7, "denominator": 100}
    assert "ten-by-ten grid" in lesson["visual"]
    example = view["worked_example"]
    assert example is not None, "worked example missing"
    assert example["answer"] == "0.07"
    assert "7/100" in example["prompt"]

    # --- fresh practice: no decimal_grid, reduced fraction is equivalent ---
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    attempt = resp.json()
    assert attempt["skill_id"] == SKILL_ID
    assert attempt["kind"] == "decimal_place_value"
    assert attempt["status"] == "in_progress"
    assert attempt["assistance"] == "none"
    keys = set(_recursive_keys(attempt))
    assert "decimal_grid" not in keys
    assert PRIVATE_KEY_NAMES.isdisjoint(keys)
    match = PRACTICE_PROMPT.fullmatch(attempt["prompt"])
    assert match is not None, attempt["prompt"]
    numerator = int(match.group("numerator"))
    denominator = int(match.group("denominator"))
    value = Fraction(numerator, denominator)
    resp = client.post(
        f"/api/attempts/{attempt['attempt_id']}/submit",
        json={"answer": _reduced_fraction(numerator, denominator)},
    )
    assert resp.status_code == 200, resp.text
    practice = resp.json()
    assert practice["correct"] is True, practice
    assert practice["verified"] is True, practice
    assert practice["graded"] is True, practice
    assert Fraction(practice["parsed"]) == value, practice
    assert practice["mastered"] is False, practice
    resp = client.get(f"/api/skills/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["mastered"] is False

    # --- full hint progression + exact decimal is still not mastery --------
    resp = client.post(f"/api/practice/{SKILL_ID}")
    assert resp.status_code == 200, resp.text
    hinted = resp.json()
    hinted_keys = set(_recursive_keys(hinted))
    assert "decimal_grid" not in hinted_keys
    assert PRIVATE_KEY_NAMES.isdisjoint(hinted_keys)
    match = PRACTICE_PROMPT.fullmatch(hinted["prompt"])
    assert match is not None, hinted["prompt"]
    numerator = int(match.group("numerator"))
    denominator = int(match.group("denominator"))
    hinted_value = Fraction(numerator, denominator)
    revealed = []
    for expected_level in (1, 2, 3):
        resp = client.post(f"/api/attempts/{hinted['attempt_id']}/hint")
        assert resp.status_code == 200, resp.text
        hint = resp.json()
        assert hint["level"] == expected_level, hint
        assert hint["assistance"] == "hint", hint
        assert hint["hint"], hint
        hint_keys = set(_recursive_keys(hint))
        assert "decimal_grid" not in hint_keys
        assert PRIVATE_KEY_NAMES.isdisjoint(hint_keys)
        revealed.append(hint["hint"])
    assert len(set(revealed)) == 3, "hint progression must be distinct"
    persisted_hint = store.get_attempt(hinted["attempt_id"])
    assert persisted_hint["hint_level"] == 3
    assert persisted_hint["assistance"] == "hint"
    resp = client.post(
        f"/api/attempts/{hinted['attempt_id']}/submit",
        json={"answer": _decimal_literal(numerator, denominator)},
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
    assert persisted["parsed"] == str(hinted_value)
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
    assert [q["application"] for q in start["questions"]] == [True] + [False] * 9
    application = start["questions"][0]
    assert application["position"] == 0
    assert "battery gauge" in application["prompt"]
    assert "robot motion" not in application["prompt"]
    resp = client.post(
        f"/api/checkpoints/{start['checkpoint_id']}/submit",
        json={"answers": _derived_answers(start["questions"], mixed=False)},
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
    assert confirmation["kind"] == "confirmation"
    assert confirmation["skill_id"] == SKILL_ID
    assert confirmation["total"] == 10
    assert confirmation["min_correct"] == 8
    assert confirmation["checkpoint_id"] != start["checkpoint_id"]
    assert PRIVATE_KEY_NAMES.isdisjoint(set(_recursive_keys(confirmation)))
    fresh_prompts = [q["prompt"] for q in confirmation["questions"]]
    assert len(fresh_prompts) == 10
    assert len(set(fresh_prompts)) == 10
    assert set(fresh_prompts).isdisjoint(prompts)
    assert [q["application"] for q in confirmation["questions"]] == [True] + [False] * 9
    fresh_application = confirmation["questions"][0]
    assert fresh_application["position"] == 0
    assert "battery gauge" in fresh_application["prompt"]
    assert "robot motion" not in fresh_application["prompt"]
    for question in confirmation["questions"][1:]:
        assert "robot motion" in question["prompt"], question["prompt"]
    resp = client.post(
        f"/api/checkpoints/{confirmation['checkpoint_id']}/submit",
        json={"answers": _derived_answers(confirmation["questions"], mixed=True)},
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
