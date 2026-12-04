"""Original lesson content for CBSE12-MAT-01B: reading matrix entries.

This module is authored data only. It imports no application code, mounts no
routes and is not wired into the API, graph or generator yet. The public
shapes are JSON-ready dictionaries so a later activation step can expose them
unchanged.

The lesson reads one designated cell from a fixed two-by-three matrix table:
rows run across, columns run down, dimensions are described as rows x
columns, and a position is named row first then column with both counts
starting at 1 in mathematics — many programming languages count from 0
instead. The worked cell is row 2, column 3, written a₂₃, which holds -3. The
fixed table means the example can never leak a generated variant's answer.

Future mapping note: this original English explanation is intended to sit
against one atomic slice of the official CBSE Class XII Matrices chapter,
page 7. It is not official exam text and makes no chapter-complete claim.
"""

MATRIX_ENTRY_LESSON = {
    "title": "Reading matrix entries",
    "visual": (
        "Plain-text matrix table with 2 rows and 3 columns. "
        "Row 1: [4, -2, 7]. "
        "Row 2: [0, 5, -3]. "
        "Column 1: 4 in row 1, 0 in row 2. "
        "Column 2: -2 in row 1, 5 in row 2. "
        "Column 3: 7 in row 1, -3 in row 2. "
        "The target cell is row 2, column 3, which holds -3; in matrix "
        "notation that entry is a₂₃ = -3."
    ),
    "steps": [
        "A matrix is a rectangular array of numbers: the numbers are called entries, each horizontal line of entries is a row, and each vertical line of entries is a column.",
        "The dimensions of a matrix are described as rows × columns, with the number of rows first and the number of columns second; the table shown has dimensions 2 × 3, meaning two rows and three columns.",
        "Name an entry by its row first and its column second: the entry in row 2, column 3 is written a₂₃, where the first subscript is the row number and the second subscript is the column number.",
        "In mathematics, row and column counts start at 1: the top row is row 1 and the leftmost column is column 1. Many programming languages start at 0 instead, so what mathematics calls row 1 is their index 0; keep the mathematical 1-based reading when you read a matrix by hand.",
        "Never swap the two positions: a₂₃ means row 2, column 3, not row 3, column 2. Swapping the subscripts asks for a different cell, and here row 3 does not exist at all because the table has only two rows.",
        "Apply this to the table: row 2 is [0, 5, -3], and counting from the left, its third entry is -3, so a₂₃ = -3.",
    ],
    "why": (
        "In computing, image and robot-map grids are indexed by row and then "
        "column: a pixel or map cell is addressed by its row first and its "
        "column second, so swapping the two addresses picks a different cell "
        "and the orientation must match the grid."
    ),
    "matrix_table": {
        "entries": [[4, -2, 7], [0, 5, -3]],
        "target_row": 2,
        "target_column": 3,
    },
}

MATRIX_ENTRY_WORKED_EXAMPLE = {
    "title": "Example: reading a₂₃ from the table",
    "prompt": (
        "Using the 2 × 3 matrix table, what is the entry in row 2, column 3? "
        "Give the exact integer."
    ),
    "steps": [
        "Read the row number first: the first subscript is 2, so go down to row 2, which is [0, 5, -3].",
        "Read the column number second: the second subscript is 3, so count three columns across that row, starting from the left.",
        "The third entry of row 2 is -3, and the entry at row 2, column 3 is written a₂₃.",
        "Check the order: row 2, column 3 selects -3; swapping the positions would select a different cell, so the subscripts must stay in row-then-column order.",
    ],
    "answer": "-3",
}

# Three hints, from naming the grid directions to applying the counting rule.
# They are deliberately method-only: no digit of any kind, no worked entry, no
# target position and no answer.
MATRIX_ENTRY_HINTS = [
    "Start with the shape: rows run across the table and columns run down it, so decide which direction each word names before you look for a cell.",
    "Read the position in the order it is written: the first number names the row and the second number names the column.",
    "Count both rows and columns from one, and keep the row first; do not swap the two positions or switch to the zero-based counting that many programming languages use.",
]

__all__ = [
    "MATRIX_ENTRY_HINTS",
    "MATRIX_ENTRY_LESSON",
    "MATRIX_ENTRY_WORKED_EXAMPLE",
]
