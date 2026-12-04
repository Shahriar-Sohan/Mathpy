"""Original lesson content for FOUND-04B: tenths and hundredths.

This module is authored data only. It imports no application code, mounts no
routes and is not wired into the API, graph or generator yet. The public
shapes are JSON-ready dictionaries so a later activation step can expose them
unchanged.

The lesson teaches the two decimal places that matter here: tenths and
hundredths. One whole is subdivided into ten rows and ten columns of equal
cells, so each cell is one hundredth of the whole. Seven hundredths is 0.07,
not 0.7: the tenths place is empty, and an explicit zero keeps the seven in
the hundredths place. Seven tenths is 70/100 and also 0.70, and 0.70 = 0.7:
an internal zero changes the place, while a trailing zero never changes the
value.

The worked example is fixed at 7/100, so it can never leak a generated
variant's answer. Its answer is the exact decimal 0.07.
"""

DECIMAL_PLACE_VALUE_LESSON = {
    "title": "Tenths and hundredths",
    "visual": (
        "One whole drawn as a ten-by-ten grid: ten rows and ten columns of "
        "one hundred equal cells, with seven of those cells marked with an "
        "asterisk (*). Plain-text alternative for the diagram: the whole is "
        "a ten-by-ten grid of equal cells; seven cells carry an asterisk; "
        "each asterisked cell is one hundredth of the whole; the marked "
        "cells are read only from their asterisk."
    ),
    "steps": [
        "Picture one whole subdivided into ten rows and ten columns of equal cells: the ten-by-ten grid has one hundred cells, and each cell is one hundredth of the whole.",
        "The tenths place counts ten equal parts of the whole, so one tenth holds exactly ten cells; the hundredths place counts single cells, so one hundredth is one cell.",
        "Seven hundredths is 7/100 and is written as 0.07: the tenths place is empty, so it is written as an explicit zero before the seven — 0.07, not 0.7, because 0.7 would be seven tenths, which is 70 hundredths.",
        "Seven tenths is 7/10, which is 70/100 and is written as 0.70: 0.70 = 0.7. An internal zero (a zero between the decimal point and a nonzero digit) changes the place, while a trailing zero at the end never changes the value.",
    ],
    "why": (
        "In computing, fixed-unit storage keeps hundredths as integer ticks "
        "— seven hundredths is the integer seven in a unit of "
        "one hundredth — so values are compared exactly with integer "
        "arithmetic and never need rounding."
    ),
    # Optional future schema key, fixed at the worked context (7/100). A later
    # activation step may expose it unchanged; it is omitted from the core
    # shape by callers that do not need it.
    "decimal_grid": {
        "numerator": 7,
        "denominator": 100,
    },
}

DECIMAL_PLACE_VALUE_WORKED_EXAMPLE = {
    "title": "Example: writing 7/100 as an exact decimal",
    "prompt": (
        "Give the exact decimal for 7/100. Answer with the exact decimal "
        "only, not an approximation."
    ),
    "steps": [
        "Name the places: the tenths place counts ten equal parts of the whole and the hundredths place counts single cells in a ten-by-ten grid.",
        "7/100 counts seven one-hundredth cells, so the hundredths digit is 7 and the tenths place is empty.",
        "Write the empty tenths place as an explicit zero: 0.07 — not 0.7, which would be seven tenths (70 hundredths), and not 0.70 either.",
        "Check: 0.07 = 7 hundredths = 7/100, exactly.",
    ],
    "answer": "0.07",
}

# Three hints, from naming the whole to performing the writing. They are
# deliberately method-only: no worked value, no worked fraction, no worked
# decimal and no answer.
DECIMAL_PLACE_VALUE_HINTS = [
    "Picture one whole as a ten-by-ten grid of equal cells: the grid is the whole divided so that each cell is one hundredth.",
    "Name the specific place the prompt asks for — tenths counts ten equal parts of the whole, hundredths counts the single cells, and the first place after the decimal point is tenths while the next is hundredths.",
    "Start with the digit you are writing: an empty place before it is written as an explicit zero, and a zero at the end is a trailing zero that never changes the value.",
]

__all__ = [
    "DECIMAL_PLACE_VALUE_HINTS",
    "DECIMAL_PLACE_VALUE_LESSON",
    "DECIMAL_PLACE_VALUE_WORKED_EXAMPLE",
]
