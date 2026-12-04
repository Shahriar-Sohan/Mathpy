"""Original lesson content for CBSE12-MAT-02D: transposing a matrix.

This module is authored data only. It imports no application code, mounts no
routes and is not wired into the API, graph or generator yet. The public
shapes are JSON-ready dictionaries so a later activation step can expose them
unchanged.

The lesson transposes the fixed 2 x 3 matrix ``[[2, -1, 4], [0, 3, -2]]``
into the 3 x 2 matrix ``[[2, 0], [-1, 3], [4, -2]]``. It teaches that each
row becomes a column in the same order and that the entry in row i, column j
moves to row j, column i with its value and sign unchanged, so no row is
reversed. Transposing twice returns the original matrix.

Future mapping note: this original English explanation is intended to sit
against one atomic slice of the official CBSE Class XII Matrices chapter,
page 7. It is not official exam text and makes no chapter-complete claim.
"""

MATRIX_TRANSPOSE_LESSON = {
    "title": "Transposing a matrix",
    "visual": (
        "Plain-text matrix diagram. "
        "Original matrix, 2 rows by 3 columns: [[2, -1, 4], [0, 3, -2]]. "
        "Row 1 is [2, -1, 4] and row 2 is [0, 3, -2]. "
        "Transposed matrix, 3 rows by 2 columns: [[2, 0], [-1, 3], [4, -2]]. "
        "Row 1 is [2, 0], row 2 is [-1, 3] and row 3 is [4, -2]. "
        "Original row 1, [2, -1, 4], becomes transposed column 1, "
        "[2, -1, 4] read from top to bottom. "
        "Original row 2, [0, 3, -2], becomes transposed column 2, "
        "[0, 3, -2] read from top to bottom."
    ),
    "steps": [
        "A transpose exchanges the rows and columns of a matrix: every row of the original becomes one column of the transpose, and every column of the original becomes one row of the transpose.",
        "The dimensions also exchange places: the original here has 2 rows and 3 columns, written 2 × 3, so its transpose has 3 rows and 2 columns, written 3 × 2.",
        "Take the rows in their original order and write each one as a column, keeping its entries in the same left-to-right order: row 1 [2, -1, 4] becomes column 1 [2, -1, 4] from top to bottom, and row 2 [0, 3, -2] becomes column 2 [0, 3, -2] from top to bottom.",
        "Equivalently, move each cell by exchanging its two position labels: the entry in row i, column j moves to row j, column i. For example, the 4 in row 1, column 3 moves to row 3, column 1, and the 0 in row 2, column 1 moves to row 1, column 2.",
        "Do not reverse a row while turning it into a column and do not change any sign: [2, -1, 4] stays [2, -1, 4] from top to bottom, so its -1 remains negative and every other entry keeps its value and sign.",
        "Writing the result row by row gives [[2, 0], [-1, 3], [4, -2]]; in answer text, use a comma between the entries of a row (the columns) and a semicolon between rows, with no brackets, so the exact answer is 2, 0; -1, 3; 4, -2.",
        "Transposing twice returns the original matrix: applying the same row-to-column swap to [[2, 0], [-1, 3], [4, -2]] gives [[2, -1, 4], [0, 3, -2]] again.",
    ],
    "why": (
        "In computing, tabular data is stored as rows and columns, and "
        "swapping those two axes is exactly a transpose: a table of readings "
        "with one row per sensor and one column per day becomes a table with "
        "one row per day and one column per sensor, so the same values are "
        "addressed by exchanged row and column positions."
    ),
    "transpose_visual": {
        "original": [[2, -1, 4], [0, 3, -2]],
        "transposed": [[2, 0], [-1, 3], [4, -2]],
    },
}

MATRIX_TRANSPOSE_WORKED_EXAMPLE = {
    "title": "Example: transposing a 2 × 3 matrix",
    "prompt": (
        "The original matrix is [[2, -1, 4], [0, 3, -2]], with 2 rows and "
        "3 columns. What is its transpose? Write the transpose with a comma "
        "between columns, a semicolon between rows, and no brackets."
    ),
    "steps": [
        "The transpose has 3 rows and 2 columns, because the original has 2 rows and 3 columns and the two dimensions exchange places.",
        "Original row 1 is [2, -1, 4]; write it as transposed column 1 in the same order, top to bottom, so column 1 is [2, -1, 4].",
        "Original row 2 is [0, 3, -2]; write it as transposed column 2 in the same order, top to bottom, so column 2 is [0, 3, -2].",
        "Read the transpose row by row: row 1 is [2, 0], row 2 is [-1, 3] and row 3 is [4, -2]. No row was reversed and no sign was changed.",
        "Write those rows with a comma between columns and a semicolon between rows, and no brackets: 2, 0; -1, 3; 4, -2.",
    ],
    "answer": "2, 0; -1, 3; 4, -2",
}

# Three hints, from the shape swap to a position check. They are deliberately
# method-only: no digit of any kind, no worked value, no answer, no target
# position and no zero-based index assumption.
MATRIX_TRANSPOSE_HINTS = [
    "Start with the shape: a transpose swaps the rows and columns, so the original row count becomes the transpose column count and the original column count becomes the transpose row count.",
    "Work through the original rows from top to bottom and keep each row's entries in their left-to-right order; write each row as one column of the transpose, from top to bottom.",
    "Check positions rather than reversing anything: an entry in a given row and column moves to the position where those two labels are exchanged, its value and sign stay the same, and transposing twice returns the original; write commas between columns and a semicolon between rows.",
]

__all__ = [
    "MATRIX_TRANSPOSE_HINTS",
    "MATRIX_TRANSPOSE_LESSON",
    "MATRIX_TRANSPOSE_WORKED_EXAMPLE",
]
