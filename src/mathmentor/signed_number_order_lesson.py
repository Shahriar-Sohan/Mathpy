"""Original lesson content for FOUND-03B: ordering signed numbers.

This module is authored data only. It imports no application code, mounts no
routes and is not wired into the API, graph or generator yet. The public
shapes are JSON-ready dictionaries so a later activation step can expose them
unchanged.

The lesson teaches how to order signed numbers on a number line: zero is the
reference, moving right increases the value, negative values come before zero
and zero before positive values, and a minus sign means below zero. The worked
pair is -7 and -2 — the answer points -7 to the left of -2 even though
|-7| = 7 is larger than |-2| = 2 — so the example can never leak a generated
variant's answer.
"""

SIGNED_NUMBER_ORDER_LESSON = {
    "title": "Ordering signed numbers",
    "visual": (
        "Number line, read left to right: -8 at the far left, then -7, -6, -5, "
        "-4, -3, -2, -1, 0, 1 and 2 at the far right. Ticks -8 through -1 are "
        "below zero, the tick 0 is at zero, and ticks 1 and 2 are above zero. "
        "Points marked at -7 and -2: -7 sits farther left than -2, so -7 is "
        "smaller."
    ),
    "steps": [
        "Use zero as the reference point: the number line is built around zero, every value on the left of zero is negative, and every value on the right of zero is positive.",
        "The minus sign means below zero: a Celsius threshold of -5 is five degrees below zero, and a counter offset of -3 means the counter sits three steps below its zero mark.",
        "Moving right along the number line always increases the value, so the value farther left is always smaller; moving left always decreases it.",
        "Negative values come before zero and zero before positive values, so negative < zero < positive.",
        "Ordering signed numbers goes by position, not by size: -7 sits to the left of -2 on the number line even though |-7| = 7 is larger than |-2| = 2, so -7 is the smaller reading.",
    ],
    "why": (
        "In computing, signed elevations and robot moves are tracked relative to zero: a drone at a signed elevation of -2 sits two metres below its start altitude, and a robot move of -3 carries it three steps back toward its start line, so zero is the reference that keeps every signed coordinate meaningful."
    ),
    "number_line": {
        "minimum": -8,
        "maximum": 2,
        "points": [-7, -2],
    },
}

SIGNED_NUMBER_ORDER_WORKED_EXAMPLE = {
    "title": "Example: ordering -7 and -2",
    "prompt": (
        "Two readings are shown: -7 and -2. Which is smaller? "
        "Give the smaller reading as a signed integer."
    ),
    "steps": [
        "Use zero as the reference: both -7 and -2 are below zero, so both are negative.",
        "Do not compare the digits: |-7| = 7 is larger than |-2| = 2, but distance from zero is not order on the line.",
        "Moving right increases the value, so -7 is plotted farther left than -2 on the number line, and the value farther left is the smaller one.",
        "Check the rule: negative < zero < positive, and between two negative readings the farther-left value is smaller — so -7 < -2 and the smaller reading is -7.",
    ],
    "answer": "-7",
}

# Three hints, from naming the reference to performing the comparison. They are
# deliberately method-only: no worked value, no answer and no practice answer.
SIGNED_NUMBER_ORDER_HINTS = [
    "Use zero as the reference point: it sits in the middle of the line, negatives are below zero on the left, and positives are above zero on the right.",
    "Compare the positions on the number line: moving right always increases the value, so the value that sits farther left is the smaller one.",
    "Do not compare the absolute sizes of the two values: being farther from zero means farther left on the line, not larger in value.",
]

__all__ = [
    "SIGNED_NUMBER_ORDER_HINTS",
    "SIGNED_NUMBER_ORDER_LESSON",
    "SIGNED_NUMBER_ORDER_WORKED_EXAMPLE",
]
