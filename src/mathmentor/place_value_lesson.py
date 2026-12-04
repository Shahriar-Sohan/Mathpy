"""Original lesson content for FOUND-02C: place value.

This module is authored data only. It imports no application code, mounts no
routes and is not wired into the API, graph or generator yet. The public
shapes are JSON-ready dictionaries so a later activation step can expose them
unchanged.

The lesson teaches the base-ten place system: the rightmost place is ones,
each place to the left is ten times the one on its right, the same digit
contributes different amounts in different places, and a zero digit marks an
empty position without contributing value.

The worked example is fixed at 5050, so it can never leak a generated
variant's answer. Its answer is the exact contribution of the tens digit:
5 x 10 = 50.
"""

PLACE_VALUE_LESSON = {
    "title": "Place value",
    "visual": "5050 = 5 x 1000 + 0 x 100 + 5 x 10 + 0 x 1",
    "steps": [
        "Read the digits from right to left: the rightmost place is the ones place.",
        "Each place to the left is ten times the place on its right, so the places are ones, tens, hundreds, and thousands.",
        "The value a digit contributes is the digit multiplied by its place: in 5050 the 5 in the thousands place contributes 5000, while the same 5 in the tens place contributes 50.",
        "A zero digit is a position marker: it contributes 0, but it keeps every digit to its left in the correct place.",
    ],
    "why": (
        "In computing, base-two positional notation (binary) follows the same "
        "place-value idea as base ten: each position is worth a power of the "
        "base, and a zero digit marks an empty position."
    ),
    "place_value_table": {
        "number": 5050,
        "highlight_place": "tens",
    },
}

PLACE_VALUE_WORKED_EXAMPLE = {
    "title": "Example: the tens digit in 5050",
    "prompt": (
        "In the number 5050, what value does the digit in the tens place "
        "contribute? Give the exact value as a whole number."
    ),
    "steps": [
        "Label the places from the right: ones, tens, hundreds, thousands.",
        "In 5050, the digit in the tens place is 5.",
        "The tens place is worth 10, so the digit contributes 5 x 10 = 50.",
        "Check with the full decomposition: 5050 = 5 x 1000 + 0 x 100 + 5 x 10 + 0 x 1 = 5000 + 0 + 50 + 0.",
    ],
    "answer": "50",
}

# Three hints, from naming the place to performing the calculation. They are
# deliberately method-only: no example number, no example digit and no answer.
PLACE_VALUE_HINTS = [
    "Name the place of the digit first, counting places from the right: ones, tens, hundreds, and thousands.",
    "Work out what that place is worth: moving one place to the left multiplies the place value by ten, starting from the ones place.",
    "Multiply the digit by the value of its place and write the product as a whole number; a zero digit holds the position but contributes zero.",
]

__all__ = [
    "PLACE_VALUE_HINTS",
    "PLACE_VALUE_LESSON",
    "PLACE_VALUE_WORKED_EXAMPLE",
]
