"""Focused app-wiring integration test for the scholarship deadline router.

One synthetic restart/isolation journey over the REAL ``create_app`` wiring:

* a fresh app over an explicit temporary database answers an empty page at
  ``GET /api/scholarships/deadlines``;
* a known canonical sourced date is created through ``POST``;
* a fresh app over the SAME temporary database reads the same record back;
* a separate database reads empty — the record never crosses databases.

No production/default learner database is touched: every app is built with an
explicit ``tmp_path`` database, and no other routes or wiring are used.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mathmentor.api import create_app

AWARD_ID = "award-2026-001"
DISPLAY_NAME = "Summer Scholarship"
ISO_DATE = "2026-06-01"
SOURCE = {"reference": "Awards Handbook", "version": "2026.1"}

EMPTY_PAGE = {"items": [], "next_after_award_id": None}


def test_scholarship_router_restart_isolation(tmp_path):
    db_path = tmp_path / "scholarship-app.db"
    app1 = create_app(db_path=db_path)
    # The real app wiring resolved the same explicit database the app store used.
    assert app1.state.store.db_path == db_path

    with TestClient(app1) as client1:
        # Empty page over the fresh database.
        page = client1.get("/api/scholarships/deadlines")
        assert page.status_code == 200, page.text
        assert page.json() == EMPTY_PAGE

        # Create one known canonical sourced date.
        created = client1.post(
            "/api/scholarships/deadlines",
            json={
                "award_id": AWARD_ID,
                "display_name": DISPLAY_NAME,
                "precision": "date",
                "iso_value": ISO_DATE,
                "source": SOURCE,
            },
        )
        assert created.status_code == 200, created.text
        record = created.json()
        assert record["award_id"] == AWARD_ID
        assert record["display_name"] == DISPLAY_NAME
        assert record["precision"] == "date"
        assert record["iso_value"] == ISO_DATE
        assert record["source"] == SOURCE

        # The same app reads the record back.
        page = client1.get("/api/scholarships/deadlines")
        assert page.status_code == 200, page.text
        assert page.json() == {"items": [record], "next_after_award_id": None}

    # Restart: a fresh app over the SAME temporary database reads the same record.
    app2 = create_app(db_path=db_path)
    assert app2.state.store.db_path == db_path
    with TestClient(app2) as client2:
        page = client2.get("/api/scholarships/deadlines")
        assert page.status_code == 200, page.text
        assert page.json() == {"items": [record], "next_after_award_id": None}

    # Isolation: a separate database reads empty.
    other_db = tmp_path / "elsewhere.db"
    app3 = create_app(db_path=other_db)
    assert app3.state.store.db_path == other_db
    with TestClient(app3) as client3:
        page = client3.get("/api/scholarships/deadlines")
        assert page.status_code == 200, page.text
        assert page.json() == EMPTY_PAGE
