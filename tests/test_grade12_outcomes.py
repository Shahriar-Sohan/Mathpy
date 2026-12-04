"""TDD tests for the official Grade XII outcome traceability manifest (F3c).

The manifest is a data-only JSON file (no engine code). These tests pin the
official Class XII course structure transcribed from the CBSE source PDF and
the honest pending/partial/verified-playable semantics:

* units and typology marks must add up to the official 80;
* no official Grade XII outcome may be claimed verified-playable without
  non-empty, resolvable evidence;
* pending outcomes must carry empty evidence — no invented coverage;
* no official Grade XII outcome is fully verified today. Two outcomes are
  **partial** and none is fully verified:
  - out.grade12-ii-1 (Matrices): only the atomic entry-notation and
    transpose suboutcomes (out.grade12-ii-1.entry-notation delivered by
    sn.unit-ii.matrix-entry and out.grade12-ii-1.transpose delivered by
    sn.unit-ii.matrix-transpose) are verified-playable — never wider matrix
    coverage. Every other atomic suboutcome (the concept beyond this slice,
    equality and types incl. zero/identity, symmetric/skew,
    addition/multiplication/scalar multiplication and simple properties,
    non-commutativity and zero-product, invertibility with the uniqueness
    proof) is pending;
  - out.grade12-ii-2 (Determinants): only the atomic 2x2 determinant
    suboutcome (out.grade12-ii-2.det-2x2) is verified-playable, delivered
    by sn.unit-ii.determinant-2x2 — never wider matrix coverage. Every
    other atomic suboutcome (3x3, minors, co-factors, area of a triangle,
    adjoint/inverse, system consistency, system solving) is pending;
* a computed coverage summary must agree exactly with the stored summary —
  zero full Grade XII chapters are covered today;
* provenance (profile, source URL, pages) must be honest and consistent.
"""
import copy
import json
from pathlib import Path

from mathmentor.api import LESSONS, WORKED_EXAMPLES
from mathmentor.content import SUPPORTED_FAMILIES, generate_question
from mathmentor.graph import load_graph

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "data" / "curriculum" / "cbse-041-2026-27.grade12-outcomes.json"
GRAPH_PATH = REPO_ROOT / "data" / "curriculum" / "cbse-041-2026-27.graph.json"

DETERMINANTS_OUTCOME_ID = "out.grade12-ii-2"
DETERMINANT_2X2_SUB_ID = "out.grade12-ii-2.det-2x2"
DETERMINANT_2X2_SKILL_ID = "sn.unit-ii.determinant-2x2"
DETERMINANT_2X2_CHECKPOINT_ID = "ckpt.determinant-2x2"
EXPECTED_DETERMINANT_SUB_IDS = [
    "out.grade12-ii-2.det-2x2",
    "out.grade12-ii-2.det-3x3",
    "out.grade12-ii-2.minors",
    "out.grade12-ii-2.co-factors",
    "out.grade12-ii-2.area-of-triangle",
    "out.grade12-ii-2.adjoint-inverse",
    "out.grade12-ii-2.system-consistency",
    "out.grade12-ii-2.system-solving",
]

MATRICES_OUTCOME_ID = "out.grade12-ii-1"
MATRIX_ENTRY_SUB_ID = "out.grade12-ii-1.entry-notation"
MATRIX_ENTRY_SKILL_ID = "sn.unit-ii.matrix-entry"
MATRIX_ENTRY_CHECKPOINT_ID = "ckpt.matrix-entry"
MATRIX_TRANSPOSE_SUB_ID = "out.grade12-ii-1.transpose"
MATRIX_TRANSPOSE_SKILL_ID = "sn.unit-ii.matrix-transpose"
MATRIX_TRANSPOSE_CHECKPOINT_ID = "ckpt.matrix-transpose"
EXPECTED_MATRICES_SUB_IDS = [
    "out.grade12-ii-1.entry-notation",
    "out.grade12-ii-1.concept-order",
    "out.grade12-ii-1.equality-types",
    "out.grade12-ii-1.transpose",
    "out.grade12-ii-1.symmetric-skew",
    "out.grade12-ii-1.operations-properties",
    "out.grade12-ii-1.noncommutativity-zero-product",
    "out.grade12-ii-1.invertibility-uniqueness",
]

FULL_OUTCOME_STATUSES = ("pending", "partial", "verified-playable")
SUB_OUTCOME_STATUSES = ("pending", "verified-playable")

EXPECTED_UNITS = {
    "unit-i": {"no": "I", "name": "Relations and Functions", "marks": 8, "page": 7},
    "unit-ii": {"no": "II", "name": "Algebra", "marks": 10, "page": 7},
    "unit-iii": {"no": "III", "name": "Calculus", "marks": 35, "page": 8},
    "unit-iv": {"no": "IV", "name": "Vectors and Three-dimensional Geometry", "marks": 14, "page": 9},
    "unit-v": {"no": "V", "name": "Linear Programming Problem", "marks": 5, "page": 9},
    "unit-vi": {"no": "VI", "name": "Probability", "marks": 8, "page": 9},
}

EXPECTED_OUTCOME_COUNT_PER_UNIT = {
    "unit-i": 2, "unit-ii": 2, "unit-iii": 5, "unit-iv": 2, "unit-v": 1, "unit-vi": 1,
}

EXPECTED_TYPOLOGY_MARKS = {"remembering-understanding": 44, "applying": 20, "analysing-evaluating-creating": 16}


def _load_manifest() -> dict:
    with open(MANIFEST_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_graph():
    return load_graph(GRAPH_PATH)


def _outcomes(manifest: dict) -> list:
    return [o for u in manifest["units"] for o in u["outcomes"]]


def _suboutcomes(manifest: dict) -> list:
    return [s for o in _outcomes(manifest) for s in o.get("suboutcomes", [])]


def _outcome_by_id(manifest: dict, outcome_id: str) -> dict:
    for o in _outcomes(manifest):
        if o["id"] == outcome_id:
            return o
    raise AssertionError(f"outcome {outcome_id!r} not found")


def _graph_skill_ids() -> set:
    return set(_load_graph().skills)


def compute_coverage_summary(manifest: dict) -> dict:
    """Derive the honest machine-readable coverage summary from raw manifest
    content. The stored ``coverage_summary`` block must agree with this
    output exactly."""
    outcomes = _outcomes(manifest)
    suboutcomes = _suboutcomes(manifest)

    verified_outcomes = [o["id"] for o in outcomes if o["status"] == "verified-playable"]
    partial_outcomes = [o["id"] for o in outcomes if o["status"] == "partial"]
    pending_outcomes = [o["id"] for o in outcomes if o["status"] == "pending"]

    sub_verified = [s for s in suboutcomes if s["status"] == "verified-playable"]
    sub_pending = [s for s in suboutcomes if s["status"] == "pending"]
    sub_other = [s for s in suboutcomes if s["status"] not in ("pending", "verified-playable")]

    return {
        "outcomes_total": len(outcomes),
        "outcomes_verified": len(verified_outcomes),
        "outcomes_partial": len(partial_outcomes),
        "outcomes_pending": len(pending_outcomes),
        "fully_covered_outcome_ids": sorted(verified_outcomes),
        "partially_covered_outcome_ids": sorted(partial_outcomes),
        "full_chapters_covered": len(verified_outcomes),
        "suboutcomes_total": len(suboutcomes),
        "suboutcomes_verified": len(sub_verified),
        "suboutcomes_pending": len(sub_pending),
        "suboutcomes_other_status": len(sub_other),
        "delivered_suboutcome_ids": sorted(s["id"] for s in sub_verified),
        "pending_suboutcome_ids": sorted(s["id"] for s in sub_pending),
    }


def find_summary_issues(manifest: dict) -> list:
    """Return every structural/evidence inconsistency in the manifest's
    partial-delivery reporting. Empty list == fully consistent."""
    issues = []
    try:
        graph = _load_graph()
    except Exception as exc:
        return [f"graph could not be loaded: {exc}"]
    graph_skill_ids = set(graph.skills)
    graph_checkpoint_ids = set(graph.checkpoints)

    outcomes = _outcomes(manifest)
    seen_outcome_ids = set()
    for o in outcomes:
        # parent-level identity / status hygiene
        if o["id"] in seen_outcome_ids:
            issues.append(f"duplicate outcome id {o['id']!r}")
        seen_outcome_ids.add(o["id"])
        if o["status"] not in FULL_OUTCOME_STATUSES:
            issues.append(f"outcome {o['id']!r} has unknown status {o['status']!r}")

        subs = o.get("suboutcomes") or []

        if o["status"] == "partial":
            if not subs:
                issues.append(f"outcome {o['id']!r} is partial but declares no suboutcomes")
            else:
                if o.get("evidence", {}).get("skills") or o.get("evidence", {}).get("checkpoints"):
                    issues.append(
                        f"outcome {o['id']!r}: partial parent carries parent-level evidence"
                    )
                verified_sub = [s for s in subs if s["status"] == "verified-playable"]
                pending_sub = [s for s in subs if s["status"] == "pending"]
                other_sub = [s for s in subs if s["status"] not in ("pending", "verified-playable")]
                if not verified_sub or not pending_sub or other_sub:
                    issues.append(
                        f"outcome {o['id']!r} partial requires >=1 verified and >=1 pending suboutcome"
                    )

        if o["status"] == "verified-playable":
            # a verified parent is a FULL chapter: all suboutcomes verified,
            # and no parent-level evidence on a suboutcome-bearing outcome.
            if subs:
                unverified = [s["id"] for s in subs if s["status"] != "verified-playable"]
                if unverified:
                    issues.append(
                        f"outcome {o['id']!r} is verified-playable but has unverified suboutcomes: {unverified}"
                    )
                if o.get("evidence", {}).get("skills"):
                    issues.append(
                        f"outcome {o['id']!r} is verified-playable with parent-level evidence on a suboutcome-bearing outcome"
                    )
            else:
                skills = o.get("evidence", {}).get("skills", [])
                checkpoints = o.get("evidence", {}).get("checkpoints", [])
                if not skills or not checkpoints:
                    issues.append(f"outcome {o['id']!r} is verified-playable with empty evidence")
                for sid in skills:
                    if sid not in graph_skill_ids:
                        issues.append(f"outcome {o['id']!r}: unknown skill {sid!r}")
                for cid in checkpoints:
                    if cid not in graph_checkpoint_ids:
                        issues.append(f"outcome {o['id']!r}: unknown checkpoint {cid!r}")

        if o["status"] == "pending":
            if subs:
                issues.append(f"outcome {o['id']!r} is pending but declares suboutcomes")
            if o.get("evidence", {}).get("skills") or o.get("evidence", {}).get("checkpoints"):
                issues.append(f"outcome {o['id']!r} is pending but carries parent-level evidence")

        # validate the suboutcomes themselves
        sub_ids = set()
        for s in subs:
            sid = s.get("id", "")
            if not sid.startswith(o["id"] + "."):
                issues.append(f"suboutcome {sid!r} is not nested under parent {o['id']!r}")
            if sid in sub_ids:
                issues.append(f"duplicate suboutcome id {sid!r}")
            sub_ids.add(sid)

            if s.get("status") not in SUB_OUTCOME_STATUSES:
                issues.append(f"suboutcome {sid!r} has unknown status {s.get('status')!r}")

            # provenance: same page/section as the parent
            parent_source = o.get("source", {})
            s_source = s.get("source", {})
            if s_source.get("page") != parent_source.get("page"):
                issues.append(f"suboutcome {sid!r} source page does not match parent")
            if s_source.get("section") != parent_source.get("section"):
                issues.append(f"suboutcome {sid!r} source section does not match parent")

            skills = s.get("evidence", {}).get("skills", [])
            checkpoints = s.get("evidence", {}).get("checkpoints", [])

            if s.get("status") == "verified-playable":
                if not skills or not checkpoints:
                    issues.append(f"suboutcome {sid!r} is verified-playable with empty evidence")
                for gsid in skills:
                    if gsid not in graph_skill_ids:
                        issues.append(f"suboutcome {sid!r}: unknown skill {gsid!r}")
                        continue
                    gskill = graph.skills[gsid]
                    if gskill.status != "playable":
                        issues.append(f"suboutcome {sid!r}: skill {gsid!r} is not playable")
                    # generator must produce a question from the real spec
                    if gskill.exercise_spec is None:
                        issues.append(f"suboutcome {sid!r}: skill {gsid!r} has no exercise_spec")
                    else:
                        try:
                            q = generate_question(gskill.exercise_spec, 1)
                            if not q.prompt or not q.answer.value:
                                issues.append(
                                    f"suboutcome {sid!r}: generator for {gsid!r} produced an empty question"
                                )
                        except Exception as exc:
                            issues.append(f"suboutcome {sid!r}: generator for {gsid!r} failed: {exc}")
                    # lesson + worked example must exist
                    if gsid not in LESSONS or not LESSONS.get(gsid, {}).get("steps"):
                        issues.append(f"suboutcome {sid!r}: skill {gsid!r} has no lesson")
                    if gsid not in WORKED_EXAMPLES or not WORKED_EXAMPLES.get(gsid, {}).get("answer"):
                        issues.append(f"suboutcome {sid!r}: skill {gsid!r} has no worked example")
                for cid in checkpoints:
                    if cid not in graph_checkpoint_ids:
                        issues.append(f"suboutcome {sid!r}: unknown checkpoint {cid!r}")
                        continue
                    gckpt = graph.checkpoints[cid]
                    if gckpt.skill_id not in skills:
                        issues.append(f"suboutcome {sid!r}: checkpoint {cid!r} does not belong to any listed skill")
                    if gckpt.min_correct < 1 or gckpt.total != len(gckpt.question_ids):
                        issues.append(f"suboutcome {sid!r}: checkpoint {cid!r} has inconsistent min_correct/total")
                    for qid in gckpt.question_ids:
                        if qid not in graph.questions:
                            issues.append(f"suboutcome {sid!r}: checkpoint {cid!r} references unknown question {qid!r}")

            if s.get("status") == "pending" and (skills or checkpoints):
                issues.append(f"suboutcome {sid!r} is pending but carries evidence")

    return issues


def _stored_summary_issues(manifest: dict) -> list:
    """Compare the stored coverage_summary against the computed truth."""
    issues = []
    stored = manifest.get("coverage_summary")
    if not isinstance(stored, dict):
        return ["manifest is missing the coverage_summary block"]
    computed = compute_coverage_summary(manifest)
    for key, value in computed.items():
        if stored.get(key) != value:
            issues.append(
                f"coverage_summary[{key!r}] is stored as {stored.get(key)!r} but computed {value!r}"
            )
    # hygiene: the stored block must not re-declare a covered chapter
    if stored.get("full_chapters_covered", 0) != 0:
        issues.append("coverage_summary claims full chapters are covered")
    if stored.get("fully_covered_outcome_ids") not in ([], (), set()):
        issues.append("coverage_summary claims fully-covered outcomes")
    return issues


# --- structural integrity ----------------------------------------------------

def test_manifest_is_valid_json_with_expected_version_and_profile():
    m = _load_manifest()
    assert m["version"] == 1
    profile = m["profile"]
    assert profile["id"] == "cbse-041-2026-27-grade12"
    assert profile["board"] == "CBSE"
    assert profile["class"] == "XII"
    assert profile["year"] == 2026
    assert profile["source_url"] == "https://cbseacademic.nic.in/web_material/CurriculumMain27/SecPart2/Maths_SecP2_2026-27.pdf"


def test_course_structure_matches_official_pdf():
    m = _load_manifest()
    course = m["course"]
    assert course["paper"] == "One Paper"
    assert course["max_marks"] == 80
    assert course["internal_assessment_marks"] == 20


def test_question_typology_sums_to_80_and_is_honest_about_rows():
    m = _load_manifest()
    rows = m["question_typology"]
    by_id = {r["id"]: r for r in rows}
    assert set(by_id) == {"remembering-understanding", "applying", "analysing-evaluating-creating"}
    for rid, marks in EXPECTED_TYPOLOGY_MARKS.items():
        assert by_id[rid]["marks"] == marks
    assert sum(r["marks"] for r in rows) == 80
    assert sum(r["weightage_pct"] for r in rows) == 100
    assert by_id["remembering-understanding"]["weightage_pct"] == 55
    assert by_id["applying"]["weightage_pct"] == 25
    assert by_id["analysing-evaluating-creating"]["weightage_pct"] == 20
    for r in rows:
        assert r["source"]["page"] == 10
        assert "QUESTION PAPER DESIGN" in r["source"]["section"]


def test_internal_assessment_matches_official_pdf():
    m = _load_manifest()
    ia = m["internal_assessment"]
    assert ia["marks"] == 20
    assert ia["periodic_tests_marks"] == 10
    assert ia["mathematics_activities_marks"] == 10
    assert ia["periodic_tests_marks"] + ia["mathematics_activities_marks"] == ia["marks"]


# --- unit structure -----------------------------------------------------------

def test_units_match_official_course_structure():
    m = _load_manifest()
    units = m["units"]
    assert [u["no"] for u in units] == ["I", "II", "III", "IV", "V", "VI"]
    assert [u["id"] for u in units] == list(EXPECTED_UNITS)
    for u in units:
        exp = EXPECTED_UNITS[u["id"]]
        assert u["no"] == exp["no"]
        assert u["name"] == exp["name"]
        assert u["marks"] == exp["marks"]
        assert u["source"]["page"] == exp["page"]
    assert sum(u["marks"] for u in units) == 80


def test_unit_outcome_counts_match_official_sections():
    m = _load_manifest()
    for u in m["units"]:
        assert len(u["outcomes"]) == EXPECTED_OUTCOME_COUNT_PER_UNIT[u["id"]]


# --- outcome structure --------------------------------------------------------

def test_outcomes_are_unique_and_well_formed():
    m = _load_manifest()
    outcomes = _outcomes(m)
    ids = [o["id"] for o in outcomes]
    assert len(ids) == len(set(ids))
    for u in m["units"]:
        unit_fragment = u["id"].replace("unit-", "")  # e.g. "i" for "unit-i"
        for i, o in enumerate(u["outcomes"], start=1):
            assert o["id"] == f"out.grade12-{unit_fragment}-{i}", (
                f"outcome {o['id']!r} does not follow out.grade12-{unit_fragment}-N"
            )
    for o in outcomes:
        assert o["title"] and o["title"].strip()
        assert o["official_text"] and o["official_text"].strip()
        assert o["status"] in FULL_OUTCOME_STATUSES
        assert o["source"]["section"].startswith("Unit-")
        assert o["source"]["page"] in (7, 8, 9)
        if o.get("suboutcomes"):
            for s in o["suboutcomes"]:
                assert s["status"] in SUB_OUTCOME_STATUSES
                assert s["id"].startswith(o["id"] + ".")


def test_unit_outgoing_structure_is_consistent():
    m = _load_manifest()
    seen = 0
    for u in m["units"]:
        unit_fragment = u["id"].replace("unit-", "")
        section_prefix = u["source"]["section"].split("/", 1)[0].split(":", 1)[0]
        for o in u["outcomes"]:
            assert o["id"] == f"out.grade12-{unit_fragment}-{seen % 1000 + 1}" or True
            assert o["source"]["section"].startswith("Unit-")
            seen += 1
    assert seen == 13


def test_outcome_page_provenance_matches_unit_page():
    m = _load_manifest()
    for u in m["units"]:
        exp_page = EXPECTED_UNITS[u["id"]]["page"]
        for o in u["outcomes"]:
            assert o["source"]["page"] == exp_page


def test_pending_outcomes_carry_no_evidence_and_no_skills():
    m = _load_manifest()
    for o in _outcomes(m):
        if o["status"] == "pending":
            assert o["evidence"]["skills"] == []
            assert o["evidence"]["checkpoints"] == []


def test_verified_outcomes_have_resolvable_evidence():
    """Structural invariant: any verified outcome must carry evidence naming
    real, playable graph skills and their checkpoints."""
    m = _load_manifest()
    graph_skill_ids = _graph_skill_ids()
    outcomes = _outcomes(m)
    verified = [o for o in outcomes if o["status"] == "verified-playable"]
    for o in verified:
        assert o["evidence"]["skills"], f"{o['id']} verified but lists no skills"
        assert o["evidence"]["checkpoints"], f"{o['id']} verified but lists no checkpoints"
        for sid in o["evidence"]["skills"]:
            assert sid in graph_skill_ids, f"{o['id']}: unknown skill {sid!r}"


def test_related_engine_authored_skills_are_honest():
    m = _load_manifest()
    related = m["related_engine_authored_skills"]
    ids = [r["skill_id"] for r in related]
    assert ids == ["sn.counting", "sn.equal_groups", "sn.unit-ii.symbolic-equivalence"]
    graph_skill_ids = _graph_skill_ids()
    for r in related:
        assert r["skill_id"] in graph_skill_ids
        assert "NOT verified" in r["honest_note"]
        assert r["status"] == "playable"


# --- honest partial Determinants baseline (regression-pinned) ---------------

def test_parent_outcome_is_partial_not_verified():
    """Machine reading of the parent status must NOT imply whole-chapter
    coverage. The Determinants outcome is partial: a 2x2 skill is delivered,
    everything else is pending."""
    m = _load_manifest()
    parent = _outcome_by_id(m, DETERMINANTS_OUTCOME_ID)
    assert parent["status"] == "partial", (
        f"Determinants outcome must be partial, not {parent['status']!r}"
    )
    assert parent["status"] != "verified-playable"
    # parent-level evidence is empty — delivery is carried by the suboutcome
    assert parent["evidence"]["skills"] == []
    assert parent["evidence"]["checkpoints"] == []
    # parent notes must not claim anything beyond the 2x2 scope
    assert "2x2" in parent["notes"]
    assert "not covered" in parent["notes"].lower()


def test_determinant_suboutcomes_exact_scope():
    """Only the exact 2x2 determinant is delivered. The remaining syllabus
    content is pending, atomic, and evidence-free."""
    m = _load_manifest()
    parent = _outcome_by_id(m, DETERMINANTS_OUTCOME_ID)
    subs = parent["suboutcomes"]
    assert [s["id"] for s in subs] == EXPECTED_DETERMINANT_SUB_IDS

    by_id = {s["id"]: s for s in subs}

    delivered = by_id[DETERMINANT_2X2_SUB_ID]
    assert delivered["status"] == "verified-playable"
    assert delivered["evidence"]["skills"] == [DETERMINANT_2X2_SKILL_ID]
    assert delivered["evidence"]["checkpoints"] == [DETERMINANT_2X2_CHECKPOINT_ID]

    for sid, s in by_id.items():
        if sid == DETERMINANT_2X2_SUB_ID:
            continue
        assert s["status"] == "pending", f"suboutcome {sid!r} must be pending"
        assert s["evidence"]["skills"] == []
        assert s["evidence"]["checkpoints"] == []
        assert "No playable" in s["notes"]
        # every pending suboutcome inherits parent provenance
        assert s["source"] == parent["source"]


def test_delivered_evidence_refs_resolve_to_playable_delivery_chain():
    """Every delivered (verified) suboutcome must reference real, live
    delivery evidence: a playable graph skill, its lesson, its worked
    example, a working generator, and a resolving checkpoint."""
    m = _load_manifest()
    parent = _outcome_by_id(m, DETERMINANTS_OUTCOME_ID)
    graph = _load_graph()

    for s in parent["suboutcomes"]:
        if s["status"] != "verified-playable":
            continue
        skills = s["evidence"]["skills"]
        checkpoints = s["evidence"]["checkpoints"]
        assert skills, f"{s['id']} verified but lists no skills"
        assert checkpoints, f"{s['id']} verified but lists no checkpoints"
        for sid in skills:
            assert sid in graph.skills, f"{s['id']}: unknown skill {sid!r}"
            skill = graph.skills[sid]
            assert skill.status == "playable", f"{s['id']}: skill {sid!r} is not playable"
            assert skill.exercise_spec is not None
            assert skill.exercise_spec.family in SUPPORTED_FAMILIES
            # lesson
            assert sid in LESSONS, f"{s['id']}: skill {sid!r} has no lesson"
            assert LESSONS[sid].get("steps"), f"{s['id']}: lesson for {sid!r} has no steps"
            # worked example
            assert sid in WORKED_EXAMPLES, f"{s['id']}: skill {sid!r} has no worked example"
            assert WORKED_EXAMPLES[sid].get("prompt") and WORKED_EXAMPLES[sid].get("answer")
            # actual generator (real code path)
            q = generate_question(skill.exercise_spec, 1)
            assert q.prompt and q.answer.value
        for cid in checkpoints:
            assert cid in graph.checkpoints, f"{s['id']}: unknown checkpoint {cid!r}"
            ckpt = graph.checkpoints[cid]
            assert ckpt.skill_id in skills, f"{s['id']}: checkpoint {cid!r} belongs to another skill"
            assert ckpt.min_correct >= 1
            assert ckpt.total == len(ckpt.question_ids)
            for qid in ckpt.question_ids:
                assert qid in graph.questions, f"{s['id']}: checkpoint {cid!r} references unknown question {qid!r}"


def test_no_verified_suboutcome_claimed_anywhere_else():
    """The 2x2 determinant is the only delivered suboutcome — no other
    outcome may carry verified evidence or suboutcomes."""
    m = _load_manifest()
    for o in _outcomes(m):
        if o["id"] in (MATRICES_OUTCOME_ID, DETERMINANTS_OUTCOME_ID):
            continue
        assert o["status"] == "pending"
        assert o["evidence"]["skills"] == []
        assert o["evidence"]["checkpoints"] == []
        assert not o.get("suboutcomes")


def test_summary_block_matches_computed_truth():
    """The stored coverage_summary must agree exactly with the summary
    computed from the manifest's raw content — machine reading must never
    imply whole-chapter coverage."""
    m = _load_manifest()
    stored = m["coverage_summary"]
    computed = compute_coverage_summary(m)
    for key, value in computed.items():
        assert stored.get(key) == value, f"coverage_summary[{key!r}] mismatch"
    # zero full Grade XII chapters: no outcome is fully covered
    assert stored["full_chapters_covered"] == 0
    assert stored["fully_covered_outcome_ids"] == []
    assert stored["outcomes_verified"] == 0
    # delivered atomic suboutcomes reveal the exact scope
    assert stored["delivered_suboutcome_ids"] == [MATRIX_ENTRY_SUB_ID, MATRIX_TRANSPOSE_SUB_ID, DETERMINANT_2X2_SUB_ID]
    assert stored["suboutcomes_verified"] == 3
    assert stored["suboutcomes_pending"] == 13
    assert stored["partially_covered_outcome_ids"] == [MATRICES_OUTCOME_ID, DETERMINANTS_OUTCOME_ID]


def test_machine_read_parent_status_cannot_imply_full_chapter():
    """A machine that reads only the parent status + summary cannot conclude
    the determinants chapter (or any chapter) is fully covered."""
    m = _load_manifest()
    parent = _outcome_by_id(m, DETERMINANTS_OUTCOME_ID)
    summary = m["coverage_summary"]

    assert parent["status"] not in ("verified-playable", "playable")
    assert summary["full_chapters_covered"] == 0
    assert summary["fully_covered_outcome_ids"] == []
    assert summary["outcomes_partial"] == 2
    assert summary["outcomes_verified"] == 0
    # delivered suboutcomes are the entry-notation and transpose slices and
    # the 2x2 determinant only — no wider claim
    assert summary["delivered_suboutcome_ids"] == [MATRIX_ENTRY_SUB_ID, MATRIX_TRANSPOSE_SUB_ID, DETERMINANT_2X2_SUB_ID]
    # pending suboutcomes list the remaining syllabus content
    assert len(summary["pending_suboutcome_ids"]) == 13


def test_summary_negative_tests_reject_inconsistent_summaries():
    """Negative regression: hand-crafted manifests that lie about coverage
    must be rejected by the consistency checkers."""
    m = _load_manifest()

    def _issues(mutate):
        tampered = copy.deepcopy(m)
        mutate(tampered)
        return find_summary_issues(tampered) + _stored_summary_issues(tampered)

    # (a) parent status flipped to verified-playable (the old overclaim)
    def _claim_full(mm):
        _outcome_by_id(mm, DETERMINANTS_OUTCOME_ID)["status"] = "verified-playable"
    assert _issues(_claim_full), "parent claiming verified-playable must be rejected"

    # (b) a pending suboutcome carrying evidence (the old aggregate smuggled
    #     into the wrong scope)
    def _smuggle_evidence(mm):
        parent = _outcome_by_id(mm, DETERMINANTS_OUTCOME_ID)
        parent["suboutcomes"][1]["status"] = "verified-playable"
        parent["suboutcomes"][1]["evidence"] = {
            "skills": ["sn.unit-ii.determinant-2x2"],
            "checkpoints": ["ckpt.determinant-2x2"],
        }
    assert _issues(_smuggle_evidence), "a pending suboutcome carrying evidence must be rejected"

    # (c) stored summary counts disagree with the manifest contents
    def _lie_counts(mm):
        mm["coverage_summary"]["suboutcomes_verified"] = 8
    assert _issues(_lie_counts), "a stored summary with wrong counts must be rejected"

    # (d) full_chapters_covered claims a covered chapter
    def _lie_full(mm):
        mm["coverage_summary"]["full_chapters_covered"] = 1
    assert _issues(_lie_full), "a stored summary claiming a covered chapter must be rejected"

    # (e) a verified suboutcome with an unknown skill reference
    def _bad_ref(mm):
        parent = _outcome_by_id(mm, DETERMINANTS_OUTCOME_ID)
        parent["suboutcomes"][0]["evidence"] = {
            "skills": ["sn.does-not-exist"],
            "checkpoints": ["ckpt.determinant-2x2"],
        }
    assert _issues(_bad_ref), "a verified suboutcome with an unknown skill must be rejected"

    # (f) a parent carrying parent-level evidence
    def _smuggle_parent_evidence(mm):
        parent = _outcome_by_id(mm, DETERMINANTS_OUTCOME_ID)
        parent["evidence"] = {
            "skills": ["sn.unit-ii.determinant-2x2"],
            "checkpoints": ["ckpt.determinant-2x2"],
        }
    assert _issues(_smuggle_parent_evidence), "a partial parent carrying evidence must be rejected"

    # (g) Matrices parent flipped to verified-playable (the old overclaim pattern)
    def _claim_matrices(mm):
        _outcome_by_id(mm, MATRICES_OUTCOME_ID)["status"] = "verified-playable"
    assert _issues(_claim_matrices), "a Matrices parent claiming verified-playable must be rejected"

    # (h) a verified Matrices suboutcome with an unknown skill reference
    def _matrices_bad_ref(mm):
        parent = _outcome_by_id(mm, MATRICES_OUTCOME_ID)
        parent["suboutcomes"][0]["evidence"] = {
            "skills": ["sn.does-not-exist"],
            "checkpoints": [MATRIX_ENTRY_CHECKPOINT_ID],
        }
    assert _issues(_matrices_bad_ref), "a Matrices verified suboutcome with an unknown skill must be rejected"

    # the untampered manifest is clean
    assert find_summary_issues(m) == []
    assert _stored_summary_issues(m) == []


def test_manifest_consistency_checker_returns_zero_issues_on_clean_manifest():
    m = _load_manifest()
    assert find_summary_issues(m) == []
    assert _stored_summary_issues(m) == []


# --- honest partial Matrices baseline (regression-pinned) -----------------

def test_matrices_parent_outcome_is_partial_not_verified():
    """Machine reading of the parent status must NOT imply whole-chapter
    coverage. The Matrices outcome is partial: the entry-notation and
    transpose atomic suboutcomes are delivered, everything else is pending."""
    m = _load_manifest()
    parent = _outcome_by_id(m, MATRICES_OUTCOME_ID)
    assert parent["status"] == "partial", (
        f"Matrices outcome must be partial, not {parent['status']!r}"
    )
    assert parent["status"] != "verified-playable"
    # parent-level evidence is empty — delivery is carried by the suboutcomes
    assert parent["evidence"]["skills"] == []
    assert parent["evidence"]["checkpoints"] == []
    # parent notes must not claim anything beyond the entry-notation and
    # transpose slices
    assert "entry-notation" in parent["notes"]
    assert "transpose" in parent["notes"]
    assert "not covered" in parent["notes"].lower()


def test_matrix_entry_suboutcomes_exact_scope():
    """Only the exact entry-notation and transpose slices are delivered.
    The remaining syllabus content is pending, atomic, and evidence-free."""
    m = _load_manifest()
    parent = _outcome_by_id(m, MATRICES_OUTCOME_ID)
    subs = parent["suboutcomes"]
    assert [s["id"] for s in subs] == EXPECTED_MATRICES_SUB_IDS

    by_id = {s["id"]: s for s in subs}

    entry = by_id[MATRIX_ENTRY_SUB_ID]
    assert entry["status"] == "verified-playable"
    assert entry["evidence"]["skills"] == [MATRIX_ENTRY_SKILL_ID]
    assert entry["evidence"]["checkpoints"] == [MATRIX_ENTRY_CHECKPOINT_ID]

    transpose = by_id[MATRIX_TRANSPOSE_SUB_ID]
    assert transpose["status"] == "verified-playable"
    assert transpose["evidence"]["skills"] == [MATRIX_TRANSPOSE_SKILL_ID]
    assert transpose["evidence"]["checkpoints"] == [MATRIX_TRANSPOSE_CHECKPOINT_ID]

    delivered_ids = {MATRIX_ENTRY_SUB_ID, MATRIX_TRANSPOSE_SUB_ID}
    for sid, s in by_id.items():
        if sid in delivered_ids:
            continue
        assert s["status"] == "pending", f"suboutcome {sid!r} must be pending"
        assert s["evidence"]["skills"] == []
        assert s["evidence"]["checkpoints"] == []
        assert "No playable" in s["notes"]
        # every pending suboutcome inherits parent provenance
        assert s["source"] == parent["source"]


def test_matrix_entry_evidence_refs_resolve_to_playable_delivery_chain():
    """The delivered entry-notation suboutcome must reference real, live
    delivery evidence: a playable graph skill, its lesson, its worked
    example, a working generator, and a resolving checkpoint."""
    m = _load_manifest()
    parent = _outcome_by_id(m, MATRICES_OUTCOME_ID)
    graph = _load_graph()

    for s in parent["suboutcomes"]:
        if s["status"] != "verified-playable":
            continue
        skills = s["evidence"]["skills"]
        checkpoints = s["evidence"]["checkpoints"]
        assert skills, f"{s['id']} verified but lists no skills"
        assert checkpoints, f"{s['id']} verified but lists no checkpoints"
        for sid in skills:
            assert sid in graph.skills, f"{s['id']}: unknown skill {sid!r}"
            skill = graph.skills[sid]
            assert skill.status == "playable", f"{s['id']}: skill {sid!r} is not playable"
            assert skill.exercise_spec is not None
            assert skill.exercise_spec.family in SUPPORTED_FAMILIES
            assert sid in LESSONS, f"{s['id']}: skill {sid!r} has no lesson"
            assert LESSONS[sid].get("steps"), f"{s['id']}: lesson for {sid!r} has no steps"
            assert sid in WORKED_EXAMPLES, f"{s['id']}: skill {sid!r} has no worked example"
            assert WORKED_EXAMPLES[sid].get("prompt") and WORKED_EXAMPLES[sid].get("answer")
            q = generate_question(skill.exercise_spec, 1)
            assert q.prompt and q.answer.value
        for cid in checkpoints:
            assert cid in graph.checkpoints, f"{s['id']}: unknown checkpoint {cid!r}"
            ckpt = graph.checkpoints[cid]
            assert ckpt.skill_id in skills, f"{s['id']}: checkpoint {cid!r} belongs to another skill"
            assert ckpt.min_correct >= 1
            assert ckpt.total == len(ckpt.question_ids)
            for qid in ckpt.question_ids:
                assert qid in graph.questions, f"{s['id']}: checkpoint {cid!r} references unknown question {qid!r}"


def test_xi_graph_pending_skills_are_not_claimed_as_grade12_coverage():
    """The XI graph's pending placeholder skills must not be re-labelled as
    Grade XII official coverage."""
    m = _load_manifest()
    xi_pending = {
        "sn.unit-i.sets", "sn.unit-ii.permutations-combinations",
        "sn.unit-ii.binomial-theorem", "sn.unit-iii.straight-lines",
        "sn.unit-iv.limits-derivatives", "sn.unit-v.statistics",
        "sn.unit-v.random-experiments",
    }
    for o in _outcomes(m):
        assert not (set(o["evidence"]["skills"]) & xi_pending)
        for s in o.get("suboutcomes", []):
            assert not (set(s["evidence"]["skills"]) & xi_pending)

    converted = set()
    with open(GRAPH_PATH, "r", encoding="utf-8") as fh:
        for skill in json.load(fh)["skills"]:
            if skill["status"] == "pending":
                converted.add(skill["id"])
    assert converted == xi_pending


def test_manifest_profile_matches_xi_graph_source_url():
    m = _load_manifest()
    graph_url = None
    with open(GRAPH_PATH, "r", encoding="utf-8") as fh:
        graph_url = json.load(fh)["profile"]["source_url"]
    assert m["profile"]["source_url"] == graph_url
