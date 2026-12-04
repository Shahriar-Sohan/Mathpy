"""HTTP router for scholarship award deadlines (AWARD04-B, AWARD05-A).

This module is a thin, independently mountable transport layer over the
existing AWARD03 deadline store. It exposes exactly two relative routes,
``GET /deadlines`` and ``POST /deadlines``, and owns no persistence, schema,
default database or business logic:

* the factory accepts a **trusted** ``connection_scope`` callable. It must
  return a context manager yielding one caller-owned ``sqlite3.Connection``;
  each route enters that manager for one operation and leaves release/close
  to it. This module never opens a database, never caches a connection,
  never chooses a default path and never closes or commits anything itself;
* ``limit`` is optional, defaults to 20 and must be an integer in ``1..50``;
  ``after_award_id`` is the optional keyset cursor (the previous page's last
  award id);
* the page is produced by the existing
  :func:`~mathmentor.scholarship_store.list_award_deadlines` and returned
  verbatim (``items`` plus ``next_after_award_id``); no field is added,
  removed or rewritten;
* ``POST /deadlines`` creates one explicitly identified learner deadline
  from a strict, bounded JSON object: ``award_id``, ``display_name``,
  ``precision`` (``unknown``, ``date`` or ``instant``), optional
  ``iso_value`` and optional ``source`` (``reference`` and ``version``).
  Unknown fields, non-string values and non-canonical ISO text are rejected;
  ``unknown`` carries no value, ``date`` takes a canonical plain ISO date and
  ``instant`` a canonical offset-aware ISO datetime whose offset is retained.
  There is no guessed or default award;
* the write reuses the existing
  :func:`~mathmentor.scholarship_store.save_award_deadline`; identical
  repeats are idempotent and answer 200 with the stored record, while an
  award id reused with a different payload answers a generic 409 and changes
  nothing;
* the create body is read and validated on the event loop, then the entire
  connection-scope enter/write/exit runs in one synchronous helper through
  Starlette's threadpool, so blocking SQLite never occupies the ASGI event
  loop;
* ``POST /deadlines`` requires an ``application/json`` request media type
  (type, subtype and parameter names are case-insensitive, and an optional
  ``charset`` parameter is allowed only with the UTF-8 value). A missing or
  different media type answers a fixed generic 415 before the body stream is
  read and before any connection opens;
* for requests that do declare JSON, malformed, oversized or otherwise
  rejected input fails closed with a generic 422/413 that does not reflect
  the supplied text and does not touch the database;
* a connection-scope, database or stored-payload failure is sanitized to a
  generic 503 - never an empty page, never a write verdict and never raw
  error detail;
* an absent namespaced schema reads as an empty page and creates no schema.

The router is intentionally not mounted in the production app. A future
caller can mount it with
``app.include_router(router, prefix="/api/scholarships")``.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import AbstractContextManager
from datetime import date, datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .scholarship_criteria import SourceReference
from .scholarship_store import (
    AWARD_DEADLINE_PRECISIONS,
    PRECISION_DATE,
    PRECISION_INSTANT,
    PRECISION_UNKNOWN,
    AwardDeadlineConflictError,
    AwardDeadlineUsageError,
    list_award_deadlines,
    save_award_deadline,
)

__all__ = [
    "DEADLINE_BODY_TOO_LARGE_DETAIL",
    "DEADLINE_CONFLICT_DETAIL",
    "DEADLINE_STORAGE_FAILURE_DETAIL",
    "DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL",
    "DEADLINE_WRITE_FAILURE_DETAIL",
    "DEFAULT_PAGE_LIMIT",
    "INVALID_DEADLINE_QUERY_DETAIL",
    "INVALID_DEADLINE_REQUEST_DETAIL",
    "MAX_AFTER_AWARD_ID_CHARS",
    "MAX_DEADLINE_BODY_BYTES",
    "MAX_PAGE_LIMIT",
    "ConnectionScope",
    "create_scholarship_router",
]

#: Default page size when ``limit`` is omitted.
DEFAULT_PAGE_LIMIT = 20
#: Largest page size this endpoint accepts.
MAX_PAGE_LIMIT = 50
#: Same award-id bound the deadline store accepts for a keyset cursor.
MAX_AFTER_AWARD_ID_CHARS = 512

#: Largest accepted create request body, in bytes.
MAX_DEADLINE_BODY_BYTES = 16_384

#: Fixed 422 detail; never includes the rejected query text or body.
INVALID_DEADLINE_QUERY_DETAIL = "invalid scholarship deadline request"
#: Fixed 422 detail for a malformed create request; never includes input.
INVALID_DEADLINE_REQUEST_DETAIL = "invalid scholarship deadline request"
#: Fixed 415 detail for a missing or non-JSON create media type; never input.
DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL = (
    "unsupported scholarship deadline media type"
)
#: Fixed 409 detail for an award id reused with a different payload.
DEADLINE_CONFLICT_DETAIL = (
    "scholarship deadline already exists with different data"
)
#: Fixed 503 detail; never includes database or connection error text.
DEADLINE_STORAGE_FAILURE_DETAIL = "could not read scholarship deadlines"
#: Fixed 503 detail for a failed create; never includes error text.
DEADLINE_WRITE_FAILURE_DETAIL = "could not save scholarship deadline"
#: Fixed 413 detail for an oversized create body; never includes the body.
DEADLINE_BODY_TOO_LARGE_DETAIL = "scholarship deadline request body is too large"

#: Field bounds mirror the deadline store's own accepted limits.
_MAX_DEADLINE_ID_CHARS = 512
_MAX_DEADLINE_NAME_CHARS = 512
_MAX_SOURCE_TEXT_CHARS = 512

_REQUIRED_FIELDS = frozenset({"award_id", "display_name", "precision"})
_ALLOWED_FIELDS = _REQUIRED_FIELDS | {"iso_value", "source"}
_SOURCE_FIELDS = frozenset({"reference", "version"})

ConnectionScope = Callable[[], AbstractContextManager[sqlite3.Connection]]


class _InvalidQuery(ValueError):
    """Malformed query text; the route renders only a generic 422."""


class _InvalidRequest(ValueError):
    """Malformed create request; the route renders only a generic 422."""


class _BodyTooLarge(ValueError):
    """Oversized create request; the route renders only a generic 413."""


def _parse_limit(value: str | None) -> int:
    """Parse the optional page size, failing closed on anything but 1..50."""
    if value is None:
        return DEFAULT_PAGE_LIMIT
    if not isinstance(value, str) or not value.strip():
        raise _InvalidQuery("limit")
    try:
        parsed = int(value, 10)
    except ValueError:
        raise _InvalidQuery("limit") from None
    if not 1 <= parsed <= MAX_PAGE_LIMIT:
        raise _InvalidQuery("limit")
    return parsed


def _parse_after_award_id(value: str | None) -> str | None:
    """Parse the optional keyset cursor, failing closed on malformed text."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _InvalidQuery("after_award_id")
    if len(value) > MAX_AFTER_AWARD_ID_CHARS:
        raise _InvalidQuery("after_award_id")
    return value


def _error(status_code: int, detail: str) -> JSONResponse:
    """One content-free error response; no exception or query text."""
    return JSONResponse(status_code=status_code, content={"detail": detail})


def _is_json_media_type(value: str | None) -> bool:
    """Accept exactly ``application/json`` plus an optional UTF-8 charset.

    The type, subtype and parameter names are case-insensitive. Only a
    single ``charset`` parameter is understood, and its value must be UTF-8
    (quoted or unquoted): the body is decoded as UTF-8, so no other charset
    can be honored. Unknown parameters, duplicates and malformed parameters
    are rejected rather than guessed at.
    """
    if not isinstance(value, str) or not value.isascii():
        return False
    parts = value.split(";")
    if parts[0].strip().casefold() != "application/json":
        return False

    seen_charset = False
    for parameter in parts[1:]:
        name, separator, parameter_value = parameter.partition("=")
        if not separator or name.strip().casefold() != "charset":
            return False
        if seen_charset:
            return False
        seen_charset = True
        charset = parameter_value.strip()
        if len(charset) >= 2 and charset.startswith('"') and charset.endswith('"'):
            charset = charset[1:-1].strip()
        if charset.casefold() != "utf-8":
            return False
    return True


def _request_declares_json(request: Request) -> bool:
    """Require exactly one JSON ``Content-Type`` header on the request."""
    values = request.headers.getlist("content-type")
    return len(values) == 1 and _is_json_media_type(values[0])


def _duplicate_free_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a JSON object, rejecting a repeated field name."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidRequest("duplicate field")
        result[key] = value
    return result


def _deadline_text(value: object, what: str, max_chars: int) -> str:
    """Accept one non-empty, bounded, string-only field."""
    if not isinstance(value, str) or not value.strip() or len(value) > max_chars:
        raise _InvalidRequest(what)
    return value


def _deadline_source(value: object) -> SourceReference:
    """Build the existing SourceReference from exactly reference/version."""
    if not isinstance(value, dict) or set(value) != _SOURCE_FIELDS:
        raise _InvalidRequest("source")
    try:
        return SourceReference(
            _deadline_text(
                value["reference"], "source reference", _MAX_SOURCE_TEXT_CHARS
            ),
            _deadline_text(
                value["version"], "source version", _MAX_SOURCE_TEXT_CHARS
            ),
        )
    except ValueError:
        raise _InvalidRequest("source") from None


def _deadline_value(value: object, precision: str) -> date | datetime | None:
    """Validate the optional original ISO value for the declared precision."""
    if precision == PRECISION_UNKNOWN:
        if value is not None:
            raise _InvalidRequest("unknown deadline value")
        return None
    if not isinstance(value, str):
        raise _InvalidRequest("deadline value")

    if precision == PRECISION_DATE:
        try:
            parsed_date = date.fromisoformat(value)
        except (TypeError, ValueError):
            raise _InvalidRequest("deadline value") from None
        if parsed_date.isoformat() != value:
            raise _InvalidRequest("deadline value")
        return parsed_date

    try:
        parsed_instant = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _InvalidRequest("deadline value") from None
    try:
        offset = parsed_instant.utcoffset()
    except (TypeError, ValueError, OverflowError):
        raise _InvalidRequest("deadline value") from None
    if parsed_instant.tzinfo is None or offset is None:
        raise _InvalidRequest("deadline value")
    try:
        parsed_instant.astimezone(timezone.utc)
    except OverflowError:
        raise _InvalidRequest("deadline value") from None

    # Canonical round-trip: reject non-canonical spellings such as ``Z``,
    # a space separator, missing seconds or a non-canonical offset.
    if parsed_instant.isoformat() != value:
        raise _InvalidRequest("deadline value")
    return parsed_instant


def _parse_deadline_request(raw: bytes) -> dict[str, Any]:
    """Parse and strictly validate one create body before any DB access."""
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_duplicate_free_object,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _InvalidRequest("body") from None
    if not isinstance(data, dict):
        raise _InvalidRequest("body")
    keys = set(data)
    if not _REQUIRED_FIELDS <= keys or keys - _ALLOWED_FIELDS:
        raise _InvalidRequest("fields")

    precision = data["precision"]
    if not isinstance(precision, str) or precision not in AWARD_DEADLINE_PRECISIONS:
        raise _InvalidRequest("precision")

    source_value = data.get("source")
    source = None if source_value is None else _deadline_source(source_value)
    if precision in (PRECISION_DATE, PRECISION_INSTANT) and source is None:
        raise _InvalidRequest("source")

    return {
        "award_id": _deadline_text(
            data["award_id"], "award_id", _MAX_DEADLINE_ID_CHARS
        ),
        "display_name": _deadline_text(
            data["display_name"], "display_name", _MAX_DEADLINE_NAME_CHARS
        ),
        "precision": precision,
        "deadline": _deadline_value(data.get("iso_value"), precision),
        "source": source,
    }


async def _read_deadline_body(request: Request) -> bytes:
    """Read one create body with a hard byte cap, never trusting the header."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared, 10)
        except ValueError:
            raise _InvalidRequest("content length") from None
        if length < 0:
            raise _InvalidRequest("content length")
        if length > MAX_DEADLINE_BODY_BYTES:
            raise _BodyTooLarge("content length")

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_DEADLINE_BODY_BYTES:
            raise _BodyTooLarge("streamed body")
        chunks.append(chunk)
    if total == 0:
        raise _InvalidRequest("empty body")
    return b"".join(chunks)


def _store_deadline(
    connection_scope: ConnectionScope, fields: dict[str, Any]
) -> dict[str, Any]:
    """Enter the scope, perform the write and leave it on one worker thread.

    This entire synchronous section is invoked through
    :func:`starlette.concurrency.run_in_threadpool`; exceptions propagate
    unchanged so the route can keep its existing 409/422/503 mapping.
    """
    with connection_scope() as conn:
        return save_award_deadline(conn, **fields)


def create_scholarship_router(connection_scope: ConnectionScope) -> APIRouter:
    """Build the independent scholarship deadline router.

    ``connection_scope`` is trusted server wiring: a callable returning a
    context manager that yields a caller-owned ``sqlite3.Connection``. The
    router enters the manager once per request and never opens, closes,
    caches, commits or rolls back a connection itself.

    The returned router carries the relative routes ``GET /deadlines`` and
    ``POST /deadlines``. It is not mounted in the production app; mount it with
    ``app.include_router(router, prefix="/api/scholarships")`` when desired.
    """
    if not callable(connection_scope):
        raise TypeError("connection_scope must be callable")

    router = APIRouter(tags=["scholarships"])

    @router.get("/deadlines")
    def read_deadlines(
        limit: str | None = Query(default=None),
        after_award_id: str | None = Query(default=None),
    ):
        # Query text is parsed here rather than by FastAPI's numeric
        # validation so a malformed value can never be reflected back in a
        # framework validation payload. Invalid input also never opens a
        # connection.
        try:
            parsed_limit = _parse_limit(limit)
            parsed_after_award_id = _parse_after_award_id(after_award_id)
        except _InvalidQuery:
            return _error(422, INVALID_DEADLINE_QUERY_DETAIL)

        try:
            with connection_scope() as conn:
                return list_award_deadlines(
                    conn,
                    limit=parsed_limit,
                    after_award_id=parsed_after_award_id,
                )
        except Exception:
            # A trusted scope or storage failure is an availability problem:
            # answer 503 instead of an empty page, and never leak the error.
            return _error(503, DEADLINE_STORAGE_FAILURE_DETAIL)

    @router.post("/deadlines")
    async def create_deadline(request: Request):
        # Enforce the request media type before the body stream is touched or
        # a connection is opened. A missing or non-JSON type is a fixed,
        # content-free 415; the body is never parsed and never reflected.
        if not _request_declares_json(request):
            return _error(415, DEADLINE_UNSUPPORTED_MEDIA_TYPE_DETAIL)

        # The body is read here, with a hard byte cap, rather than by a
        # framework model so malformed or oversized text can never produce a
        # reflected validation payload. Invalid input never opens a
        # connection.
        try:
            raw = await _read_deadline_body(request)
            fields = _parse_deadline_request(raw)
        except _BodyTooLarge:
            return _error(413, DEADLINE_BODY_TOO_LARGE_DETAIL)
        except _InvalidRequest:
            return _error(422, INVALID_DEADLINE_REQUEST_DETAIL)

        try:
            # Synchronous SQLite work, including the scope's enter and exit,
            # runs in the threadpool so it never blocks the event loop.
            stored = await run_in_threadpool(_store_deadline, connection_scope, fields)
        except AwardDeadlineConflictError:
            # Same id, different payload: generic conflict, row untouched.
            return _error(409, DEADLINE_CONFLICT_DETAIL)
        except AwardDeadlineUsageError:
            return _error(422, INVALID_DEADLINE_REQUEST_DETAIL)
        except Exception:
            # A trusted scope or storage failure is an availability problem:
            # answer a generic 503 and never leak the error or the input.
            return _error(503, DEADLINE_WRITE_FAILURE_DETAIL)

        # New and identical repeated writes both answer 200 with the stored
        # read model; the store owns idempotency and conflict detection.
        return JSONResponse(status_code=200, content=stored)

    return router
