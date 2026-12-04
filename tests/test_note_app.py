"""Focused app-wiring integration test for the notebook note router (NOTES-04C).

One synthetic restart/isolation journey over the REAL ``create_app`` wiring:

* a fresh app over an explicit temporary database answers an empty page at
  ``GET /api/notes``;
* a synthetic note is created through ``POST /api/notes``;
* ``GET /api/notes`` returns a summary that omits the body, while
  ``GET /api/notes/{note_id}`` returns the exact stored record;
* a fresh app over the SAME temporary database reads the same note back;
* a separate explicit database reads empty — the note never crosses
  databases.

No production/default learner database is touched: every app is built with an
explicit ``tmp_path`` database, and no other routes, frontend assets, live
listener or network are used.
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from mathmentor.api import create_app

NOTE_ID = str(uuid.UUID(int=0x0C04, version=4))
TITLE = "Synthetic notebook note"
BODY = "Line one.\nLine two: synthetic body text."

EMPTY_PAGE = {"items": [], "next_after_id": None}
SUMMARY = {"note_id": NOTE_ID, "title": TITLE, "revision": 1}
STORED = {
    "note_id": NOTE_ID,
    "title": TITLE,
    "body": BODY,
    "revision": 1,
}


def test_note_router_app_restart_and_isolation(tmp_path):
    db_path = tmp_path / "notes-app.db"
    app1 = create_app(db_path=db_path)
    # The real app wiring resolved the same explicit database the app store used.
    assert app1.state.store.db_path == db_path

    with TestClient(app1) as client1:
        # Empty page over the fresh database.
        page = client1.get("/api/notes")
        assert page.status_code == 200, page.text
        assert page.json() == EMPTY_PAGE
        assert page.headers["cache-control"] == "no-store"

        # Create one synthetic note through the mounted app.
        created = client1.post(
            "/api/notes",
            json={"note_id": NOTE_ID, "title": TITLE, "body": BODY},
        )
        assert created.status_code == 200, created.text
        assert created.json() == STORED

        # The list returns only the explicit summary: the body is absent.
        page = client1.get("/api/notes")
        assert page.status_code == 200, page.text
        assert page.json() == {"items": [SUMMARY], "next_after_id": None}
        assert "body" not in page.json()["items"][0]

        # The detail route returns the exact stored record.
        detail = client1.get(f"/api/notes/{NOTE_ID}")
        assert detail.status_code == 200, detail.text
        assert detail.json() == STORED

    # Restart: a fresh app over the SAME temporary database reads the note.
    app2 = create_app(db_path=db_path)
    assert app2.state.store.db_path == db_path
    with TestClient(app2) as client2:
        page = client2.get("/api/notes")
        assert page.status_code == 200, page.text
        assert page.json() == {"items": [SUMMARY], "next_after_id": None}

        detail = client2.get(f"/api/notes/{NOTE_ID}")
        assert detail.status_code == 200, detail.text
        assert detail.json() == STORED

    # Isolation: a separate explicit database is empty and never sees the note.
    other_db = tmp_path / "notes-app-other.db"
    app3 = create_app(db_path=other_db)
    assert app3.state.store.db_path == other_db
    with TestClient(app3) as client3:
        page = client3.get("/api/notes")
        assert page.status_code == 200, page.text
        assert page.json() == EMPTY_PAGE

        missing = client3.get(f"/api/notes/{NOTE_ID}")
        assert missing.status_code == 404
