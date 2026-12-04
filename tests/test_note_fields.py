"""TDD tests for bounded plain-text notebook field validation (NOTES-01).

Contract under test:
* ``NoteFields(title, body)`` is an immutable pair of validated strings, and
  ``validate_note_fields(title, body)`` accepts arbitrary objects and returns
  that pair or raises ``ValueError``;
* non-strings, lone surrogate code points and disallowed control characters
  are rejected;
* the title is trimmed of surrounding whitespace, must be one control-free
  line, and must measure 1..120 characters after trimming;
* the body preserves its text exactly except CRLF and bare CR, which become
  LF; it must measure 1..16000 characters after normalization and must not be
  whitespace-only;
* raw inputs are bounded before normalization/trimming (240 title characters,
  32000 body characters);
* text is plain text: no HTML processing, escaping, schema, API, persistence
  or UI behaviour is involved;
* synthetic fixtures only; no learner data, DB, network or filesystem.
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from mathmentor.note_fields import (
    NoteFields,
    NoteFieldsError,
    validate_note_fields,
)

TITLE = "Synthetic note"
BODY = "Synthetic body."

BAD_VALUES = [
    None,
    True,
    False,
    0,
    7,
    1.5,
    b"bytes",
    bytearray(b"bytes"),
    ["title"],
    ("title",),
    {"title": "value"},
    object(),
]


def _fields(title: object = TITLE, body: object = BODY) -> NoteFields:
    return validate_note_fields(title, body)


# --- Unicode and exact preservation -----------------------------------------

def test_unicode_title_and_body_are_preserved():
    title = "Équations différentielles — 微分方程式"
    body = "Résumé:\nπ ≈ 3.14159\n数学 📐\n👩🏽‍🏫 family 👨‍👩‍👧‍👦\nCafe\u0301"

    result = _fields(title, body)

    assert isinstance(result, NoteFields)
    assert result.title == title
    assert result.body == body


def test_body_whitespace_is_preserved_exactly():
    body = "  leading\n\n\ttabbed line\ntrailing  \n"
    result = _fields("  Note  ", body)

    assert result.title == "Note"
    assert result.body == body


def test_title_trims_only_surrounding_whitespace():
    assert _fields("  A   B  ", BODY).title == "A   B"


def test_body_preserves_html_looking_text_without_processing():
    title = "<b>Title &amp; more</b>"
    body = "<script>alert('x')</script> & <div>block</div>\n<div>placeholder</div>"

    result = _fields(title, body)

    assert result.title == title
    assert result.body == body


# --- Line-ending normalization ----------------------------------------------

def test_crlf_and_bare_cr_become_lf_only():
    body = "one\r\ntwo\rthree\nfour\rmixed\r\n\r\nend"
    result = _fields(BODY, body)

    assert result.body == "one\ntwo\nthree\nfour\nmixed\n\nend"
    assert "\r" not in result.body


def test_crlf_only_body_is_not_rejected_as_a_control():
    assert _fields(BODY, "one\r\ntwo").body == "one\ntwo"


def test_bare_cr_is_normalized_rather_than_rejected():
    assert _fields(BODY, "a\rb").body == "a\nb"


# --- Exact title bounds ------------------------------------------------------

def test_title_exact_bounds_are_inclusive():
    assert _fields("a", BODY).title == "a"
    assert _fields("a" * 120, BODY).title == "a" * 120


def test_title_over_120_chars_after_trim_is_rejected():
    with pytest.raises(NoteFieldsError):
        _fields("a" * 121, BODY)


def test_title_of_120_after_trim_with_surrounding_spaces_is_accepted():
    title = "  " + "a" * 120 + "  "
    assert _fields(title, BODY).title == "a" * 120


@pytest.mark.parametrize("title", ["", " ", "   ", "\u00a0", "\u3000"])
def test_title_must_have_a_non_whitespace_character(title):
    with pytest.raises(NoteFieldsError):
        _fields(title, BODY)


def test_title_raw_bound_is_checked_before_trimming():
    accepted = " " * 120 + "x" + " " * 119  # 240 raw, 1 after trim
    assert len(accepted) == 240
    assert _fields(accepted, BODY).title == "x"

    rejected = " " * 120 + "x" + " " * 120  # 241 raw, 1 after trim
    assert len(rejected) == 241
    with pytest.raises(NoteFieldsError, match="raw input"):
        _fields(rejected, BODY)


# --- Exact body bounds -------------------------------------------------------

def test_body_exact_upper_bound_is_inclusive():
    body = "a" * 16000
    result = _fields(BODY, body)

    assert len(result.body) == 16000
    assert result.body == body


def test_body_over_16000_chars_after_normalization_is_rejected():
    with pytest.raises(NoteFieldsError):
        _fields(BODY, "a" * 16001)


def test_body_raw_bound_allows_crlf_input_normalizing_to_16000():
    body = "a" + "\r\n" * 15999  # 31999 raw -> 16000 normalized
    assert len(body) == 31999

    result = _fields(BODY, body)

    assert result.body == "a" + "\n" * 15999
    assert len(result.body) == 16000


def test_body_raw_bound_rejects_32001_chars_before_normalization():
    body = "a" + "\r\n" * 16000  # 32001 raw
    assert len(body) == 32001

    with pytest.raises(NoteFieldsError, match="raw input"):
        _fields(BODY, body)


def test_raw_32000_crlf_only_body_is_still_whitespace_only():
    body = "\r\n" * 16000  # exactly 32000 raw, 16000 LF after normalization
    assert len(body) == 32000

    with pytest.raises(NoteFieldsError):
        _fields(BODY, body)


@pytest.mark.parametrize(
    "body",
    ["", " ", "   ", "\t", "\n", "\t\n \r\n", "\u00a0\u2003", "\u3000\n"],
)
def test_body_rejects_empty_or_whitespace_only_text(body):
    with pytest.raises(NoteFieldsError):
        _fields(BODY, body)


# --- Invalid input types -----------------------------------------------------

@pytest.mark.parametrize("value", BAD_VALUES)
def test_non_string_title_is_rejected(value):
    with pytest.raises(ValueError):
        _fields(value, BODY)


@pytest.mark.parametrize("value", BAD_VALUES)
def test_non_string_body_is_rejected(value):
    with pytest.raises(ValueError):
        _fields(TITLE, value)


def test_note_fields_error_is_a_value_error():
    assert issubclass(NoteFieldsError, ValueError)


# --- Controls ----------------------------------------------------------------

def test_body_allows_tab_and_lf():
    body = "column one\tcolumn two\nline two\n"
    assert _fields(BODY, body).body == body


@pytest.mark.parametrize(
    "control",
    ["\x00", "\x01", "\x07", "\x08", "\x0b", "\x0c", "\x0e", "\x1f", "\x7f", "\x85"],
)
def test_body_rejects_disallowed_control_characters(control):
    with pytest.raises(NoteFieldsError, match="control"):
        _fields(BODY, "before" + control + "after")


@pytest.mark.parametrize(
    "control",
    ["\x00", "\t", "\n", "\r", "\x0b", "\x1f", "\x7f", "\x85"],
)
@pytest.mark.parametrize("position", ["prefix", "middle", "suffix"])
def test_title_rejects_control_characters_anywhere(control, position):
    if position == "prefix":
        title = control + "Title"
    elif position == "middle":
        title = "Ti" + control + "tle"
    else:
        title = "Title" + control

    with pytest.raises(NoteFieldsError, match="control"):
        _fields(title, BODY)


# --- Unicode line/paragraph separators --------------------------------------

@pytest.mark.parametrize("separator", ["\u2028", "\u2029"])
@pytest.mark.parametrize("position", ["prefix", "middle", "suffix"])
def test_title_rejects_unicode_line_separators_anywhere(separator, position):
    if position == "prefix":
        title = separator + "Title"
    elif position == "middle":
        title = "Ti" + separator + "tle"
    else:
        title = "Title" + separator

    with pytest.raises(NoteFieldsError):
        _fields(title, BODY)


@pytest.mark.parametrize("separator", ["\u2028", "\u2029"])
def test_body_preserves_unicode_line_separators_as_ordinary_text(separator):
    body = "before" + separator + "after"

    result = _fields(BODY, body)

    assert result.body == body


# --- Surrogates --------------------------------------------------------------

@pytest.mark.parametrize("surrogate", ["\ud800", "\udbff", "\udfff", "\ud83d\ude00"])
def test_title_rejects_lone_surrogates(surrogate):
    with pytest.raises(NoteFieldsError, match="surrogate"):
        _fields("Ti" + surrogate + "tle", BODY)


@pytest.mark.parametrize("surrogate", ["\ud800", "\udbff", "\udfff", "\ud83d\ude00"])
def test_body_rejects_lone_surrogates(surrogate):
    with pytest.raises(NoteFieldsError, match="surrogate"):
        _fields(BODY, "before" + surrogate + "after")


# --- Immutability ------------------------------------------------------------

def test_note_fields_is_frozen():
    fields = _fields()

    with pytest.raises(FrozenInstanceError):
        fields.title = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        fields.body = "changed"  # type: ignore[misc]


def test_direct_construction_also_enforces_the_contract():
    with pytest.raises(NoteFieldsError):
        NoteFields(title="two\nlines", body=BODY)
    with pytest.raises(NoteFieldsError):
        NoteFields(title=TITLE, body="\x00")
