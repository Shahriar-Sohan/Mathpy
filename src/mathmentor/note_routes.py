"""Standalone HTTP router for notebook notes (NOTES-04A/04B/08C).

This module is a thin, independently mountable transport layer over the
existing :mod:`mathmentor.note_store` reader, creator and updater. It exposes
exactly four relative routes, ``GET ''``, ``GET /{note_id}``, ``POST ''``
and ``PUT /{note_id}``, and
owns no persistence, schema, migration, default database or business logic:

* the factory accepts a **trusted** ``connection_scope`` callable. It must
  return a context manager yielding one caller-owned, freshly opened
  :class:`sqlite3.Connection`; each request enters that manager once and
  leaves release/close to it. This module never opens a database, never
  caches a connection, never chooses a default path and never closes a
  connection itself. The create and update paths commit or roll back through
  ``with conn:``, and refuse a connection that already carries a caller
  transaction;
* the empty route path keeps the mount prefix itself canonical:
  ``app.include_router(router, prefix="/api/notes")`` serves ``/api/notes``
  directly (HTTP 200, no redirect) for both the list and the create
  operation, and ``/api/notes/{note_id}`` for one note (read and update).
  This module mounts nothing itself; the application mounts the router at
  ``/api/notes`` and standalone reuse mounts it with the same prefix;
* ``GET ''`` is a bounded summary page. ``limit`` defaults to 20 and accepts
  only canonical ASCII decimal text in ``1..50``; ``after_id`` is the
  optional keyset cursor and must be an exact canonical lower-case UUID v4.
  The existing :func:`mathmentor.note_store.list_notes` page is serialized
  explicitly as ``{"items": [{"note_id", "title", "revision"}],
  "next_after_id"}``: a summary never selects or returns a body;
* ``GET /{note_id}`` returns exactly ``{note_id, title, body, revision}``
  from :func:`mathmentor.note_store.get_note`, or a generic 404 when the
  note is absent;
* ``POST ''`` creates one note from exactly the JSON object keys
  ``note_id``, ``title`` and ``body``. The Content-Type must be
  ``application/json`` (an explicit UTF-8 charset parameter is tolerated)
  and the streamed body is bounded to 208 KiB before parsing. Malformed
  UTF-8/JSON, duplicate keys, extra/missing members, non-object documents,
  invalid fields and non-canonical ids answer one fixed 422 before a
  connection opens; an unsupported media type is a fixed 415 and an
  oversized body a fixed 413. The synchronous storage phase
  (:func:`mathmentor.note_store.create_note` inside ``with conn:``) runs in
  Starlette's threadpool. A new note and an identical resend both answer
  200 with the stored shape and ``Cache-Control: no-store``; a conflicting
  id answers 409; a scope/database/commit failure answers a generic 503;
* ``PUT /{note_id}`` replaces one note's title/body under a revision-checked
  compare-and-swap from exactly the JSON object keys ``title``, ``body``
  and ``expected_revision``. The same bounded stream, media-type, strict
  UTF-8/duplicate-key and content-free 415/413/422 checks apply; the path
  id must be canonical, and ``expected_revision`` must be a real strict int
  (never bool) in ``INITIAL_REVISION..MAX_REVISION``, with title/body
  validated before the database opens. The synchronous storage phase
  (:func:`mathmentor.note_store.update_note` inside ``with conn:``) runs in
  Starlette's threadpool. A successful change and the identical-payload
  no-op both answer 200 with the stored shape and ``Cache-Control:
  no-store``; a stale revision answers a fixed 409; an absent id answers the
  fixed 404; a differing payload at the maximum revision answers a fixed
  422; a scope/database/commit failure answers a generic 503;
* malformed query text, a repeated query parameter, a non-canonical path id
  or any other bounded-input violation answers a fixed, content-free 422
  before a connection is opened. Rejected text is never reflected;
* a connection-scope, SQLite, integrity or stored-row failure answers a
  fixed, content-free 503 - never an empty page, never a missing-note 404
  and never raw error or learner text;
* successful list, detail, create and update responses carry
  ``Cache-Control: no-store`` so a learner's notebook text is not cached by
  an intermediary;
* the two read endpoints are synchronous handlers, so the caller-supplied
  scope's enter/read/exit runs on Starlette's worker thread rather than the
  ASGI event loop. The create and update endpoints read the bounded request
  asynchronously (headers and stream only) and move their synchronous
  connection phases onto the same worker pool with ``run_in_threadpool``.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import AbstractContextManager
from email.message import Message
from typing import Any, Callable

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from .note_fields import NoteFieldsError, validate_note_fields
from .note_store import (
    DEFAULT_LIST_LIMIT,
    INITIAL_REVISION,
    MAX_LIST_LIMIT,
    MAX_REVISION,
    NoteConflictError,
    NotePage,
    NoteRecord,
    NoteUsageError,
    create_note,
    get_note,
    list_notes,
    update_note,
)

__all__ = [
    "DEFAULT_LIST_LIMIT",
    "INVALID_NOTE_REQUEST_DETAIL",
    "MAX_LIST_LIMIT",
    "MAX_NOTE_REQUEST_BODY_BYTES",
    "NOTE_CONFLICT_DETAIL",
    "NOTE_CREATE_FAILURE_DETAIL",
    "NOTE_UPDATE_CONFLICT_DETAIL",
    "NOTE_NOT_FOUND_DETAIL",
    "NOTE_PAYLOAD_TOO_LARGE_DETAIL",
    "NOTE_STORAGE_FAILURE_DETAIL",
    "UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL",
    "ConnectionScope",
    "create_note_router",
]

#: Fixed 422 detail; never includes rejected query, path or body text.
INVALID_NOTE_REQUEST_DETAIL = "invalid notebook note request"
#: Fixed 404 detail; never includes the requested note id.
NOTE_NOT_FOUND_DETAIL = "notebook note not found"
#: Fixed 503 detail; never includes database, scope or stored-row text.
NOTE_STORAGE_FAILURE_DETAIL = "could not read notebook notes"
#: Fixed 409 detail; never includes the conflicting id or payload.
NOTE_CONFLICT_DETAIL = "notebook note id already exists with a different payload"
#: Fixed 409 detail for an update; never includes the requested id, the
#: stored revision or any note text.
NOTE_UPDATE_CONFLICT_DETAIL = "notebook note revision is stale"
#: Fixed 503 detail for create; the same generic storage message as reads,
#: so a create failure never reveals whether the scope, schema, commit or a
#: stored row was at fault.
NOTE_CREATE_FAILURE_DETAIL = NOTE_STORAGE_FAILURE_DETAIL
#: Fixed 413 detail; never includes the rejected body or its length.
NOTE_PAYLOAD_TOO_LARGE_DETAIL = "notebook note request body is too large"
#: Fixed 415 detail; never includes the rejected Content-Type header.
UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL = "unsupported notebook note media type"

#: Largest accepted create request body: 208 KiB. The body is counted while
#: it streams, so a missing or dishonest Content-Length cannot bypass it.
MAX_NOTE_REQUEST_BODY_BYTES = 208 * 1024

#: Exact canonical lower-case UUID v4 text is 36 characters. Bound the input
#: before parsing so an arbitrarily long path or query value is rejected
#: cheaply and before any database access.
_CANONICAL_NOTE_ID_CHARS = 36
#: ``limit`` is validated as canonical decimal text bounded to the widest
#: possible value (50), so an oversized integer is rejected before ``int()``.
_MAX_LIMIT_CHARS = len(str(MAX_LIST_LIMIT))
#: ``Content-Length`` is only trusted after a short ASCII-digit check; this
#: also keeps int() from seeing an arbitrarily long header value.
_MAX_CONTENT_LENGTH_CHARS = 20
#: Exact JSON object members accepted by the create operation.
_CREATE_KEYS = frozenset({"note_id", "title", "body"})
#: Exact JSON object members accepted by the update operation.
_UPDATE_KEYS = frozenset({"title", "body", "expected_revision"})

ConnectionScope = Callable[[], AbstractContextManager[sqlite3.Connection]]


class _InvalidRequest(ValueError):
    """Malformed query, path or body input; renders only a generic 422."""


class _PayloadTooLarge(Exception):
    """The streamed create body exceeded the bound; renders only a 413."""


class _ScopeContractError(RuntimeError):
    """The trusted scope did not yield a fresh, transaction-free connection."""


def _error(status_code: int, detail: str) -> JSONResponse:
    """One content-free error response; no exception or input text."""
    return JSONResponse(status_code=status_code, content={"detail": detail})


def _ok(content: dict[str, Any]) -> JSONResponse:
    """One successful response that must never be cached."""
    return JSONResponse(
        status_code=200,
        content=content,
        headers={"Cache-Control": "no-store"},
    )


def _parse_limit(value: object) -> int:
    """Parse the optional page size as canonical decimal text in 1..50.

    Only ASCII decimal digits are accepted; signs, spaces, fractions,
    exponents, non-ASCII digits and leading zeros are all rejected. The
    length bound means an oversized value is refused before ``int()`` runs.
    """
    if value is None:
        return DEFAULT_LIST_LIMIT
    if (
        not isinstance(value, str)
        or not value
        or not value.isascii()
        or not value.isdecimal()
        or len(value) > _MAX_LIMIT_CHARS
    ):
        raise _InvalidRequest("limit")
    parsed = int(value, 10)
    if str(parsed) != value or not 1 <= parsed <= MAX_LIST_LIMIT:
        raise _InvalidRequest("limit")
    return parsed


def _parse_after_id(value: object) -> str | None:
    """Parse the optional keyset cursor as an exact canonical UUID v4."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise _InvalidRequest("after_id")
    return _canonical_note_id(value)


def _canonical_note_id(value: object) -> str:
    """Return ``value`` unchanged when it is an exact canonical UUID v4.

    This mirrors the identity contract of :mod:`mathmentor.note_store`
    without normalizing anything: upper-case, braced, ``urn:uuid:``,
    hyphenless and non-v4 values are rejected. Parsing failures are contained
    so the route can answer without chaining or echoing the rejected text.
    """
    if not isinstance(value, str) or len(value) != _CANONICAL_NOTE_ID_CHARS:
        raise _InvalidRequest("note_id")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise _InvalidRequest("note_id") from None
    if (
        parsed.version != 4
        or parsed.variant != uuid.RFC_4122
        or str(parsed) != value
    ):
        raise _InvalidRequest("note_id")
    return value


def _is_json_content_type(value: str | None) -> bool:
    """Accept only ``application/json`` with an optional UTF-8 charset.

    The media type and parameter names are case-insensitive; any other
    parameter, any repeated ``charset`` and any charset other than UTF-8 are
    rejected. Malformed header text is contained and treated as unsupported.
    """
    if not value:
        return False
    try:
        message = Message()
        message["content-type"] = value
        if message.get_content_type().lower() != "application/json":
            return False
        params = message.get_params(header="content-type", failobj=[]) or []
    except Exception:
        return False
    charset_seen = False
    # The first parameter is the media type itself.
    for name, param_value in params[1:]:
        if not isinstance(name, str) or name.lower() != "charset":
            return False
        if charset_seen:
            return False
        charset_seen = True
        if not isinstance(param_value, str) or param_value.lower() != "utf-8":
            return False
    return True


async def _read_bounded_body(request: Request) -> bytes:
    """Read the request body, refusing anything larger than the 208 KiB cap.

    A declared Content-Length is checked first, but the stream is always
    counted as well so a chunked or dishonest request cannot exceed the
    bound. The rejected body is never parsed, stored or reflected.
    """
    declared = request.headers.get("content-length")
    if declared is not None:
        if (
            not declared
            or not declared.isascii()
            or not declared.isdecimal()
            or len(declared) > _MAX_CONTENT_LENGTH_CHARS
        ):
            raise _InvalidRequest("content-length")
        if int(declared, 10) > MAX_NOTE_REQUEST_BODY_BYTES:
            raise _PayloadTooLarge("content-length")

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not isinstance(chunk, (bytes, bytearray)):
            raise _InvalidRequest("body chunk")
        total += len(chunk)
        if total > MAX_NOTE_REQUEST_BODY_BYTES:
            raise _PayloadTooLarge("stream")
        chunks.append(bytes(chunk))
    return b"".join(chunks)


def _reject_duplicate_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    """Build one JSON object, rejecting a repeated member at any depth."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidRequest("duplicate json key")
        result[key] = value
    return result


def _parse_json_object(raw: bytes) -> dict[str, Any]:
    """Decode one strict UTF-8 JSON object; every failure stays content-free."""
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
        )
    except _InvalidRequest:
        raise
    except Exception:
        # UnicodeDecodeError, JSONDecodeError, RecursionError and any other
        # decoder failure are all one fixed 422 for the caller.
        raise _InvalidRequest("body") from None
    if not isinstance(document, dict):
        raise _InvalidRequest("body")
    return document


def _validate_create_payload(raw: bytes) -> tuple[str, str, str]:
    """Validate the exact create object before any database is opened.

    Returns the canonical id and the normalized title/body. No rejected
    value is included in the raised error and no parsing exception is
    chained.
    """
    document = _parse_json_object(raw)
    if set(document) != _CREATE_KEYS:
        raise _InvalidRequest("keys")

    note_id = document["note_id"]
    title = document["title"]
    body = document["body"]
    if (
        not isinstance(note_id, str)
        or not isinstance(title, str)
        or not isinstance(body, str)
    ):
        raise _InvalidRequest("field types")

    canonical_id = _canonical_note_id(note_id)
    try:
        fields = validate_note_fields(title, body)
    except NoteFieldsError:
        raise _InvalidRequest("fields") from None
    return canonical_id, fields.title, fields.body


def _create_note_transactionally(
    connection_scope: ConnectionScope,
    note_id: str,
    title: str,
    body: str,
) -> NoteRecord:
    """Run one create on a fresh, caller-owned connection in a transaction.

    The trusted scope must yield a fresh ordinary connection with no caller
    transaction already open; otherwise the request could commit somebody
    else's pending work. ``with conn:`` commits the validated create exactly
    once on success and rolls the whole write back on any exception.
    """
    with connection_scope() as conn:
        if not isinstance(conn, sqlite3.Connection):
            raise _ScopeContractError(
                "connection_scope must yield a sqlite3.Connection"
            )
        if conn.in_transaction:
            raise _ScopeContractError(
                "connection_scope yielded a connection with an open transaction"
            )
        with conn:
            return create_note(conn, note_id, title, body)


def _validate_update_payload(raw: bytes) -> tuple[int, str, str]:
    """Validate the exact update object before any database is opened.

    Returns the strict ``expected_revision`` and the normalized title/body.
    No rejected value is included in the raised error and no parsing
    exception is chained.
    """
    document = _parse_json_object(raw)
    if set(document) != _UPDATE_KEYS:
        raise _InvalidRequest("keys")

    title = document["title"]
    body = document["body"]
    expected_revision = document["expected_revision"]
    if not isinstance(title, str) or not isinstance(body, str):
        raise _InvalidRequest("field types")
    if (
        isinstance(expected_revision, bool)
        or not isinstance(expected_revision, int)
        or expected_revision < INITIAL_REVISION
        or expected_revision > MAX_REVISION
    ):
        raise _InvalidRequest("expected_revision")
    try:
        fields = validate_note_fields(title, body)
    except NoteFieldsError:
        raise _InvalidRequest("fields") from None
    return expected_revision, fields.title, fields.body


def _update_note_transactionally(
    connection_scope: ConnectionScope,
    note_id: str,
    expected_revision: int,
    title: str,
    body: str,
) -> NoteRecord | None:
    """Run one update on a fresh, caller-owned connection in a transaction.

    The trusted scope must yield a fresh ordinary connection with no caller
    transaction already open; otherwise the request could commit somebody
    else's pending work. ``with conn:`` commits the validated update exactly
    once on success and rolls the whole write back on any exception.
    """
    with connection_scope() as conn:
        if not isinstance(conn, sqlite3.Connection):
            raise _ScopeContractError(
                "connection_scope must yield a sqlite3.Connection"
            )
        if conn.in_transaction:
            raise _ScopeContractError(
                "connection_scope yielded a connection with an open transaction"
            )
        with conn:
            return update_note(conn, note_id, expected_revision, title, body)


def _summary_page_payload(page: NotePage) -> dict[str, Any]:
    """Serialize one page explicitly; a summary never carries a body."""
    return {
        "items": [
            {
                "note_id": item.note_id,
                "title": item.title,
                "revision": item.revision,
            }
            for item in page.items
        ],
        "next_after_id": page.next_after_id,
    }


def _note_payload(record: NoteRecord) -> dict[str, Any]:
    """Serialize exactly the stored read model, including the body."""
    return {
        "note_id": record.note_id,
        "title": record.title,
        "body": record.body,
        "revision": record.revision,
    }


def create_note_router(connection_scope: ConnectionScope) -> APIRouter:
    """Build the independent notebook note router.

    ``connection_scope`` is trusted server wiring: a callable returning a
    context manager that yields one caller-owned, freshly opened
    ``sqlite3.Connection``. The router enters the manager once per request
    and never opens, closes or caches a connection itself. Reads leave the
    transaction untouched; the create and update routes use ``with conn:``
    to commit or roll back and refuse a connection that arrives with a
    transaction already open.

    The returned router carries the relative read routes ``GET ''`` and
    ``GET /{note_id}`` plus the create route ``POST ''`` and the update
    route ``PUT /{note_id}``. The returned router is never mounted by
    this module; the application mounts it at ``/api/notes`` and standalone
    reuse mounts it with ``app.include_router(router, prefix="/api/notes")``,
    which serves the canonical ``/api/notes`` URL without a redirect.
    """
    if not callable(connection_scope):
        raise TypeError("connection_scope must be callable")

    router = APIRouter(tags=["notes"])

    @router.get("")
    def read_notes(
        request: Request,
        limit: str | None = Query(default=None),
        after_id: str | None = Query(default=None),
    ):
        # All query text is parsed here rather than by FastAPI's numeric
        # validation so malformed or repeated values cannot be reflected in
        # a framework validation payload. Invalid input never opens a
        # connection.
        try:
            if (
                len(request.query_params.getlist("limit")) > 1
                or len(request.query_params.getlist("after_id")) > 1
            ):
                raise _InvalidRequest("duplicate query parameter")
            parsed_limit = _parse_limit(limit)
            parsed_after_id = _parse_after_id(after_id)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        try:
            with connection_scope() as conn:
                page = list_notes(
                    conn,
                    limit=parsed_limit,
                    after_id=parsed_after_id,
                )
        except Exception:
            # A trusted scope, database or stored-row failure is an
            # availability/integrity problem: answer 503 instead of an empty
            # page, and never leak the error or stored learner text.
            return _error(503, NOTE_STORAGE_FAILURE_DETAIL)

        return _ok(_summary_page_payload(page))

    @router.get("/{note_id}")
    def read_note(note_id: str):
        # Validate the path identity before any connection opens; invalid
        # text is answered by one fixed 422 and never echoed.
        try:
            canonical_id = _canonical_note_id(note_id)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        try:
            with connection_scope() as conn:
                record = get_note(conn, canonical_id)
        except Exception:
            # Never turn a storage/integrity failure into a 404: the note may
            # exist and the caller must retry rather than conclude it is gone.
            return _error(503, NOTE_STORAGE_FAILURE_DETAIL)

        if record is None:
            return _error(404, NOTE_NOT_FOUND_DETAIL)
        return _ok(_note_payload(record))

    @router.post("")
    async def create_note_endpoint(request: Request) -> Response:
        # The media type is checked before a single body byte is consumed.
        content_types = request.headers.getlist("content-type")
        if (
            len(content_types) != 1
            or not _is_json_content_type(content_types[0])
        ):
            return _error(415, UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL)

        try:
            raw_body = await _read_bounded_body(request)
        except _PayloadTooLarge:
            return _error(413, NOTE_PAYLOAD_TOO_LARGE_DETAIL)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        # The exact keys, canonical id and note fields are all validated
        # before any database connection exists.
        try:
            note_id, title, body = _validate_create_payload(raw_body)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        try:
            record = await run_in_threadpool(
                _create_note_transactionally,
                connection_scope,
                note_id,
                title,
                body,
            )
        except NoteConflictError:
            # The id exists with a different validated payload; the row was
            # not changed and no private text is echoed.
            return _error(409, NOTE_CONFLICT_DETAIL)
        except Exception:
            # Scope, schema, SQLite, commit or stored-row failure: one fixed
            # 503, never an error string or learner text.
            return _error(503, NOTE_CREATE_FAILURE_DETAIL)

        # A new note and an identical idempotent resend are the same 200
        # stored shape; the mutation must never be cached.
        return _ok(_note_payload(record))

    @router.put("/{note_id}")
    async def update_note_endpoint(
        request: Request, note_id: str
    ) -> Response:
        # The media type is checked before a single body byte is consumed,
        # and the path identity before any body is streamed.
        content_types = request.headers.getlist("content-type")
        if (
            len(content_types) != 1
            or not _is_json_content_type(content_types[0])
        ):
            return _error(415, UNSUPPORTED_NOTE_MEDIA_TYPE_DETAIL)
        try:
            canonical_id = _canonical_note_id(note_id)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        try:
            raw_body = await _read_bounded_body(request)
        except _PayloadTooLarge:
            return _error(413, NOTE_PAYLOAD_TOO_LARGE_DETAIL)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        # Exact keys, strict non-bool int revision and bounded fields are all
        # validated before any database connection exists.
        try:
            expected_revision, title, body = _validate_update_payload(raw_body)
        except _InvalidRequest:
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)

        try:
            record = await run_in_threadpool(
                _update_note_transactionally,
                connection_scope,
                canonical_id,
                expected_revision,
                title,
                body,
            )
        except NoteConflictError:
            # The stored revision differs from the expected revision; the row
            # was not changed and no private text is echoed.
            return _error(409, NOTE_UPDATE_CONFLICT_DETAIL)
        except NoteUsageError:
            # A differing payload at the maximum revision cannot be
            # incremented; one fixed 422 without raw text.
            return _error(422, INVALID_NOTE_REQUEST_DETAIL)
        except Exception:
            # Scope, schema, SQLite, commit or stored-row failure: one fixed
            # 503, never an error string or learner text.
            return _error(503, NOTE_STORAGE_FAILURE_DETAIL)

        if record is None:
            # The canonical id is absent; the note was not changed.
            return _error(404, NOTE_NOT_FOUND_DETAIL)

        # A changed note and an identical-payload no-op are the same 200
        # stored shape; the mutation must never be cached.
        return _ok(_note_payload(record))

    return router
