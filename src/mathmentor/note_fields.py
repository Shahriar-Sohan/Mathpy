"""Bounded plain-text validation for notebook note fields (NOTES-01).

Scope
-----
This module is a pure normalizer/validator for the two user-authored text
fields of a notebook note: a human-readable title and a free-form body. It
does not render markup, build a schema, touch persistence, expose an API or
define any UI.

Contract
--------
* ``title`` and ``body`` must already be ``str`` instances. Every other type
  (including ``bytes`` and subclasses of ``int`` such as ``bool``) raises
  :class:`NoteFieldsError`, which is a :class:`ValueError`.
* Text is treated as plain text: HTML entities and tags are neither decoded
  nor interpreted and every character is kept verbatim apart from the
  documented line-ending normalization of the body.
* Lone UTF-16 surrogate code points are rejected in either field. A Python
  ``str`` never contains a valid surrogate *pair*: astral characters appear
  as one code point already.
* The title must be one line with no control characters (Unicode ``Cc``,
  which includes NUL, tab, CR, LF and DEL) and no line or paragraph
  separators (Unicode ``Zl``/``Zp``, U+2028/U+2029), even before trimming.
  Surrounding whitespace is then trimmed and the result must be 1..120
  characters long.
* The body preserves its text exactly, except that CRLF and bare CR become
  LF. Tab and LF are the only permitted control characters; every other
  control character, including NUL, raises an error. After normalization the
  body must be 1..16000 characters long and must not be whitespace-only.
* Raw input is bounded before trimming/normalization: at most 240 characters
  for the title and at most 32000 characters for the body. Raw bounds are
  length checks only: they do not run before the type check.

Legitimate titles/bodies beginning or ending with spaces or tabs are
normalized/preserved as described above. The returned :class:`NoteFields`
instance is frozen; create instances through :func:`validate_note_fields`.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

__all__ = [
    "MAX_BODY_CHARS",
    "MAX_RAW_BODY_CHARS",
    "MAX_RAW_TITLE_CHARS",
    "MAX_TITLE_CHARS",
    "MIN_BODY_CHARS",
    "MIN_TITLE_CHARS",
    "NoteFields",
    "NoteFieldsError",
    "validate_note_fields",
]

MIN_TITLE_CHARS = 1
MAX_TITLE_CHARS = 120
MAX_RAW_TITLE_CHARS = 240
MIN_BODY_CHARS = 1
MAX_BODY_CHARS = 16000
MAX_RAW_BODY_CHARS = 32000

_BODY_ALLOWED_CONTROLS = frozenset({"\t", "\n"})
_NO_ALLOWED_CONTROLS = frozenset()
_TITLE_LINE_SEPARATORS = frozenset({"\u2028", "\u2029"})


class NoteFieldsError(ValueError):
    """A note title or body violates the bounded plain-text contract."""


def _require_string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise NoteFieldsError(
            f"{field} must be a string, got {type(value).__name__}"
        )
    return value


def _reject_lone_surrogates(value: str, field: str) -> None:
    for index, character in enumerate(value):
        code_point = ord(character)
        if 0xD800 <= code_point <= 0xDFFF:
            raise NoteFieldsError(
                f"{field} contains a lone surrogate at index {index} "
                f"(U+{code_point:04X})"
            )


def _first_disallowed_control(
    value: str, allowed: frozenset[str]
) -> str | None:
    for character in value:
        if character not in allowed and unicodedata.category(character) == "Cc":
            return character
    return None


def _first_title_line_separator(value: str) -> str | None:
    for character in value:
        if character in _TITLE_LINE_SEPARATORS:
            return character
    return None


def _clean_title(value: object) -> str:
    raw = _require_string(value, "title")
    if len(raw) > MAX_RAW_TITLE_CHARS:
        raise NoteFieldsError(
            f"title raw input is {len(raw)} characters; "
            f"the maximum is {MAX_RAW_TITLE_CHARS}"
        )
    _reject_lone_surrogates(raw, "title")
    separator = _first_title_line_separator(raw)
    if separator is not None:
        raise NoteFieldsError(
            "title must be a single line with no Unicode line or paragraph "
            f"separators; found U+{ord(separator):04X}"
        )
    control = _first_disallowed_control(raw, _NO_ALLOWED_CONTROLS)
    if control is not None:
        raise NoteFieldsError(
            "title must be a single line with no control characters; "
            f"found U+{ord(control):04X}"
        )
    title = raw.strip()
    if not title:
        raise NoteFieldsError(
            "title must contain at least one non-whitespace character"
        )
    if len(title) > MAX_TITLE_CHARS:
        raise NoteFieldsError(
            f"title is {len(title)} characters after trimming; "
            f"the maximum is {MAX_TITLE_CHARS}"
        )
    return title


def _clean_body(value: object) -> str:
    raw = _require_string(value, "body")
    if len(raw) > MAX_RAW_BODY_CHARS:
        raise NoteFieldsError(
            f"body raw input is {len(raw)} characters; "
            f"the maximum is {MAX_RAW_BODY_CHARS}"
        )
    _reject_lone_surrogates(raw, "body")
    body = raw.replace("\r\n", "\n").replace("\r", "\n")
    control = _first_disallowed_control(body, _BODY_ALLOWED_CONTROLS)
    if control is not None:
        raise NoteFieldsError(
            f"body contains a disallowed control character U+{ord(control):04X}"
        )
    if not body.strip():
        raise NoteFieldsError(
            "body must contain at least one non-whitespace character"
        )
    if len(body) > MAX_BODY_CHARS:
        raise NoteFieldsError(
            f"body is {len(body)} characters after normalization; "
            f"the maximum is {MAX_BODY_CHARS}"
        )
    return body


@dataclass(frozen=True)
class NoteFields:
    """An immutable, validated notebook title/body pair.

    The title is trimmed of surrounding whitespace; the body keeps its text
    exactly except for CRLF/bare-CR to LF normalization. Instances are frozen
    and can only be built with valid field values.
    """

    title: str
    body: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", _clean_title(self.title))
        object.__setattr__(self, "body", _clean_body(self.body))


def validate_note_fields(title: object, body: object) -> NoteFields:
    """Validate and normalize a raw title/body pair.

    Args:
        title: Raw title input. Must be a ``str``; surrounding whitespace is
            trimmed and the result must be 1..120 control-free characters.
        body: Raw body input. Must be a ``str``; CRLF and bare CR are
            normalized to LF and the result must be 1..16000 characters with
            at least one non-whitespace character, preserving all other
            characters exactly.

    Returns:
        A frozen :class:`NoteFields` with the normalized values.

    Raises:
        NoteFieldsError: (a ``ValueError``) for a non-string input, raw input
            over the 240/32000 character bounds, lone surrogates, a title
            with control characters or line/paragraph separators, a trimmed
            title length outside 1..120, or a body with disallowed controls,
            a normalized length outside 1..16000, or whitespace-only content.
    """
    return NoteFields(title=title, body=body)  # type: ignore[arg-type]
