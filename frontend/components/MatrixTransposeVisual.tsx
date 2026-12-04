// Accessible original-to-transposed matrix comparison visual (CBSE12-MAT-02E)
// — a static, lesson-only pair of native tables for a 2–3 × 2–3 matrix.
// It renders from validated props, has no controls, and never animates.

import type { CSSProperties } from 'react';

type Matrix = readonly (readonly number[])[];

export type MatrixTransposeVisualData = {
  original: Matrix;
  transposed: Matrix;
};

type MatrixTransposeVisualProps = MatrixTransposeVisualData;

type Highlight = 'first-row' | 'first-column';

const MIN_SIZE = 2;
const MAX_SIZE = 3;
const MIN_ENTRY = -9;
const MAX_ENTRY = 9;

// A double outline is a structural, non-colour cue: the accent token ties the
// original row and the transposed column together, while the double pattern,
// the bold weight and the visible legend carry the meaning without relying on
// hue alone.
const highlightedCellStyle: CSSProperties = {
  outline: '4px double var(--accent)',
  outlineOffset: -4,
  fontWeight: 700,
};

const shellStyle: CSSProperties = {
  width: '100%',
  minWidth: 0,
  maxWidth: 680,
  margin: 0,
  boxSizing: 'border-box',
};

const gridStyle: CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 248px), 1fr))',
  gap: 12,
  alignItems: 'start',
  width: '100%',
  minWidth: 0,
};

const panelStyle: CSSProperties = {
  minWidth: 0,
  maxWidth: '100%',
  boxSizing: 'border-box',
  padding: 8,
  border: '1px solid var(--line)',
  borderRadius: 10,
  background: 'var(--panel)',
  color: 'var(--ink)',
};

const tableStyle: CSSProperties = {
  width: '100%',
  maxWidth: '100%',
  borderCollapse: 'collapse',
  borderSpacing: 0,
  tableLayout: 'fixed',
  fontSize: 13,
  lineHeight: 1.25,
};

const captionStyle: CSSProperties = {
  captionSide: 'top',
  padding: '0 0 6px',
  textAlign: 'left',
  fontSize: 13,
  fontWeight: 700,
  lineHeight: 1.25,
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
  whiteSpace: 'normal',
  overflowWrap: 'anywhere',
};

const cornerCellStyle: CSSProperties = {
  padding: 0,
  border: 0,
};

const headCellStyle: CSSProperties = {
  padding: '5px 3px',
  borderBottom: '1px solid var(--line)',
  fontSize: 'clamp(10px, 3vw, 12px)',
  fontWeight: 600,
  lineHeight: 1.15,
  textAlign: 'center',
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
  overflowWrap: 'anywhere',
};

const rowHeadCellStyle: CSSProperties = {
  padding: '5px 5px',
  borderTop: '1px solid var(--line)',
  borderRight: '1px solid var(--line)',
  fontSize: 'clamp(10px, 3vw, 12px)',
  fontWeight: 600,
  lineHeight: 1.15,
  textAlign: 'left',
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
  overflowWrap: 'anywhere',
};

const entryCellStyle: CSSProperties = {
  padding: '5px 3px',
  borderTop: '1px solid var(--line)',
  fontSize: 'clamp(14px, 4vw, 17px)',
  fontWeight: 600,
  lineHeight: 1.1,
  textAlign: 'center',
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
};

const legendStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  flexWrap: 'wrap',
  gap: 8,
  margin: '10px 0 0',
  fontSize: 12,
  lineHeight: 1.4,
  color: 'var(--ink)',
};

const legendSwatchStyle: CSSProperties = {
  flex: '0 0 auto',
  width: 16,
  height: 16,
  marginTop: 1,
  boxSizing: 'border-box',
  border: '3px double var(--accent)',
  borderRadius: 2,
};

function isValidEntry(value: unknown): value is number {
  return (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= MIN_ENTRY &&
    value <= MAX_ENTRY
  );
}

type ValidatedMatrix = {
  matrix: Matrix;
  rowCount: number;
  columnCount: number;
};

function validateMatrix(value: unknown): ValidatedMatrix | null {
  if (!Array.isArray(value)) return null;
  if (value.length < MIN_SIZE || value.length > MAX_SIZE) return null;

  const firstRow = value[0];
  if (!Array.isArray(firstRow)) return null;
  const columnCount = firstRow.length;
  if (columnCount < MIN_SIZE || columnCount > MAX_SIZE) return null;

  // Index loops rather than every() so sparse rows and outer holes are
  // rejected instead of silently skipped.
  for (let rowIndex = 0; rowIndex < value.length; rowIndex += 1) {
    const row = value[rowIndex];
    if (!Array.isArray(row) || row.length !== columnCount) return null;
    for (let columnIndex = 0; columnIndex < row.length; columnIndex += 1) {
      if (!isValidEntry(row[columnIndex])) return null;
    }
  }

  return { matrix: value, rowCount: value.length, columnCount };
}

type ValidatedTransposeVisual = {
  original: ValidatedMatrix;
  transposed: ValidatedMatrix;
};

// One validation path is shared by the lesson-side metadata guard and the
// component's render guard, so accepted shapes, entry bounds and the exact
// transpose relation cannot drift between the page and the rendered pair.
function validateTransposeVisual(
  value: unknown,
): ValidatedTransposeVisual | null {
  if (!value || typeof value !== 'object') return null;
  const { original, transposed } = value as {
    original?: unknown;
    transposed?: unknown;
  };
  const originalMatrix = validateMatrix(original);
  const transposedMatrix = validateMatrix(transposed);
  if (!originalMatrix || !transposedMatrix) return null;

  // The transpose relation is exact: dimensions swap and every entry in
  // original row i, column j must equal the entry in transposed row j,
  // column i with its value and sign unchanged.
  if (
    transposedMatrix.rowCount !== originalMatrix.columnCount ||
    transposedMatrix.columnCount !== originalMatrix.rowCount
  ) {
    return null;
  }

  for (let rowIndex = 0; rowIndex < originalMatrix.rowCount; rowIndex += 1) {
    for (
      let columnIndex = 0;
      columnIndex < originalMatrix.columnCount;
      columnIndex += 1
    ) {
      if (
        transposedMatrix.matrix[columnIndex][rowIndex] !==
        originalMatrix.matrix[rowIndex][columnIndex]
      ) {
        return null;
      }
    }
  }

  return { original: originalMatrix, transposed: transposedMatrix };
}

// Pure guard for the lesson DTO's `transpose_visual`. It validates the
// authored shape so the page can narrow untrusted lesson JSON before passing
// it to the component.
export function isBoundValidTransposeVisual(
  value: unknown,
): value is MatrixTransposeVisualData {
  return validateTransposeVisual(value) !== null;
}

type MatrixTableProps = {
  matrix: Matrix;
  rowCount: number;
  columnCount: number;
  highlight: Highlight;
  caption: string;
};

function MatrixTable({
  matrix,
  rowCount,
  columnCount,
  highlight,
  caption,
}: MatrixTableProps) {
  return (
    <div style={panelStyle}>
      <table style={tableStyle}>
        <caption style={captionStyle}>{caption}</caption>
        <thead>
          <tr>
            <td style={cornerCellStyle} />
            {Array.from({ length: columnCount }, (_, columnIndex) => {
              const highlighted =
                highlight === 'first-column' && columnIndex === 0;
              return (
                <th
                  key={columnIndex}
                  scope="col"
                  style={
                    highlighted
                      ? { ...headCellStyle, ...highlightedCellStyle }
                      : headCellStyle
                  }
                >
                  {`Column ${columnIndex + 1}`}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, rowIndex) => {
            const rowHighlighted =
              highlight === 'first-row' && rowIndex === 0;
            return (
              <tr key={rowIndex}>
                <th
                  scope="row"
                  style={
                    rowHighlighted
                      ? { ...rowHeadCellStyle, ...highlightedCellStyle }
                      : rowHeadCellStyle
                  }
                >
                  {`Row ${rowIndex + 1}`}
                </th>
                {row.map((entry, columnIndex) => {
                  const highlighted =
                    highlight === 'first-row'
                      ? rowIndex === 0
                      : columnIndex === 0;
                  return (
                    <td
                      key={columnIndex}
                      style={
                        highlighted
                          ? { ...entryCellStyle, ...highlightedCellStyle }
                          : entryCellStyle
                      }
                    >
                      {entry}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function MatrixTransposeVisual(
  props: MatrixTransposeVisualProps | null | undefined,
) {
  const validated = validateTransposeVisual(props);
  if (!validated) return null;
  const { original: originalMatrix, transposed: transposedMatrix } = validated;

  return (
    <figure style={shellStyle}>
      <div style={gridStyle}>
        <MatrixTable
          matrix={originalMatrix.matrix}
          rowCount={originalMatrix.rowCount}
          columnCount={originalMatrix.columnCount}
          highlight="first-row"
          caption={`Original: ${originalMatrix.rowCount} rows × ${originalMatrix.columnCount} columns`}
        />
        <MatrixTable
          matrix={transposedMatrix.matrix}
          rowCount={transposedMatrix.rowCount}
          columnCount={transposedMatrix.columnCount}
          highlight="first-column"
          caption={`Transposed: ${transposedMatrix.rowCount} rows × ${transposedMatrix.columnCount} columns`}
        />
      </div>
      <figcaption style={legendStyle}>
        <span style={legendSwatchStyle} />
        <span>
          <strong>First row becomes first column.</strong>{' '}
          The outlined first row of the original is written top to bottom as
          the outlined first column of the transpose; values and signs do not
          change.
        </span>
      </figcaption>
    </figure>
  );
}
