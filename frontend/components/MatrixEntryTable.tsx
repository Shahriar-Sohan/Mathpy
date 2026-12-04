// Accessible matrix-entry table (CBSE12-MAT-01C) — a static, lesson-only
// visual for reading one entry of a 2–3 × 2–3 matrix by row and column.
// It renders from validated props, has no controls, and never animates.

import type { CSSProperties } from 'react';

type MatrixEntryTableProps = {
  entries: readonly (readonly number[])[];
  targetRow: number;
  targetColumn: number;
};

const MIN_SIZE = 2;
const MAX_SIZE = 3;
const MIN_ENTRY = -9;
const MAX_ENTRY = 9;

const visuallyHidden: CSSProperties = {
  position: 'absolute',
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  clipPath: 'inset(50%)',
  whiteSpace: 'nowrap',
  border: 0,
};

const shellStyle: CSSProperties = {
  margin: 0,
  width: '100%',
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
  fontSize: 14,
  fontWeight: 700,
  lineHeight: 1.25,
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
  padding: '5px 3px',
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

const highlightedCellStyle: CSSProperties = {
  outline: '3px solid var(--accent)',
  outlineOffset: -3,
  fontWeight: 700,
};

const legendStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 6,
  margin: '7px 0 0',
  fontSize: 11,
  lineHeight: 1.3,
  color: 'var(--ink)',
};

const legendSwatchStyle: CSSProperties = {
  flex: '0 0 auto',
  width: 12,
  height: 12,
  boxSizing: 'border-box',
  border: '2px solid var(--accent)',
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

function isValidMatrix(entries: unknown): entries is readonly (readonly number[])[] {
  if (!Array.isArray(entries)) return false;
  if (entries.length < MIN_SIZE || entries.length > MAX_SIZE) return false;

  const firstRow = entries[0];
  if (!Array.isArray(firstRow)) return false;
  const columnCount = firstRow.length;
  if (columnCount < MIN_SIZE || columnCount > MAX_SIZE) return false;

  // Index loops rather than every() so sparse arrays (holes) are rejected
  // instead of silently skipped.
  for (let rowIndex = 0; rowIndex < entries.length; rowIndex += 1) {
    const row = entries[rowIndex];
    if (!Array.isArray(row) || row.length !== columnCount) return false;
    for (let columnIndex = 0; columnIndex < row.length; columnIndex += 1) {
      if (!isValidEntry(row[columnIndex])) return false;
    }
  }
  return true;
}

function isOneBasedIndex(value: unknown, size: number): value is number {
  return (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= 1 &&
    value <= size
  );
}

type MatrixEntryTableData = {
  entries: readonly (readonly number[])[];
  target_row: number;
  target_column: number;
};

type ValidatedMatrixEntryTable = {
  entries: readonly (readonly number[])[];
  rowCount: number;
  columnCount: number;
  targetRow: number;
  targetColumn: number;
};

// One validation path is shared by the lesson-side metadata guard and the
// component's render guard, so accepted dimensions, entries and one-based
// bounds cannot drift between the page and the rendered table.
function validateMatrixEntryTable(
  entries: unknown,
  targetRow: unknown,
  targetColumn: unknown,
): ValidatedMatrixEntryTable | null {
  if (!isValidMatrix(entries)) return null;
  const rowCount = entries.length;
  const columnCount = entries[0].length;
  if (!isOneBasedIndex(targetRow, rowCount)) return null;
  if (!isOneBasedIndex(targetColumn, columnCount)) return null;
  return { entries, rowCount, columnCount, targetRow, targetColumn };
}

// Pure guard for the lesson DTO's `matrix_table`. It validates the authored
// snake_case shape so the page can narrow untrusted lesson JSON before
// passing it to the component's camelCase props.
export function isBoundValidMatrixEntryTable(
  value: unknown,
): value is MatrixEntryTableData {
  if (!value || typeof value !== 'object') return false;
  const { entries, target_row, target_column } = value as {
    entries?: unknown;
    target_row?: unknown;
    target_column?: unknown;
  };
  return validateMatrixEntryTable(entries, target_row, target_column) !== null;
}

export default function MatrixEntryTable({
  entries,
  targetRow,
  targetColumn,
}: MatrixEntryTableProps) {
  const table = validateMatrixEntryTable(entries, targetRow, targetColumn);
  if (!table) return null;
  const {
    entries: validEntries,
    rowCount,
    columnCount,
    targetRow: selectedRow,
    targetColumn: selectedColumn,
  } = table;

  return (
    <figure style={shellStyle}>
      <table style={tableStyle}>
        <caption style={captionStyle}>
          {`Matrix with ${rowCount} rows and ${columnCount} columns`}
        </caption>
        <thead>
          <tr>
            <td style={cornerCellStyle} />
            {validEntries[0].map((_, columnIndex) => (
              <th key={columnIndex} scope="col" style={headCellStyle}>
                {`Column ${columnIndex + 1}`}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {validEntries.map((row, rowIndex) => (
            <tr key={rowIndex}>
              <th scope="row" style={rowHeadCellStyle}>
                {`Row ${rowIndex + 1}`}
              </th>
              {row.map((entry, columnIndex) => {
                const highlighted =
                  rowIndex === selectedRow - 1 && columnIndex === selectedColumn - 1;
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
                    {highlighted ? (
                      <span style={visuallyHidden}> (highlighted)</span>
                    ) : null}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p style={legendStyle}>
        <span aria-hidden="true" style={legendSwatchStyle} />
        <span>{`Row ${selectedRow}, column ${selectedColumn} is highlighted.`}</span>
      </p>
    </figure>
  );
}
