// Accessible place-value table (FOUND-02B) — a static, lesson-only visual
// for a 2–4 digit example number. Not an interactive widget: it renders from
// validated props, has no controls, and never animates.

import type { CSSProperties } from 'react';

type Place = 'ones' | 'tens' | 'hundreds' | 'thousands';

type PlaceColumn = {
  key: Place;
  label: string;
  unit: number;
};

const PLACES: readonly PlaceColumn[] = [
  { key: 'thousands', label: 'Thousands', unit: 1000 },
  { key: 'hundreds', label: 'Hundreds', unit: 100 },
  { key: 'tens', label: 'Tens', unit: 10 },
  { key: 'ones', label: 'Ones', unit: 1 },
];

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

const headCellStyle: CSSProperties = {
  padding: '5px 3px',
  borderBottom: '1px solid var(--line)',
  fontSize: 'clamp(10px, 3vw, 12px)',
  fontWeight: 600,
  lineHeight: 1.15,
  textAlign: 'center',
  color: 'var(--ink)',
  overflowWrap: 'anywhere',
};

const digitCellStyle: CSSProperties = {
  padding: '4px 3px',
  fontSize: 'clamp(18px, 6vw, 22px)',
  fontWeight: 700,
  lineHeight: 1.1,
  textAlign: 'center',
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
};

const valueCellStyle: CSSProperties = {
  padding: '5px 3px',
  borderTop: '1px solid var(--line)',
  fontSize: 'clamp(11px, 3.4vw, 13px)',
  lineHeight: 1.2,
  textAlign: 'center',
  fontVariantNumeric: 'tabular-nums',
  color: 'var(--ink)',
  overflowWrap: 'anywhere',
};

const highlightedCellStyle: CSSProperties = {
  border: '2px solid var(--accent)',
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
  width: 16,
  borderTop: '3px solid var(--accent)',
};

export default function PlaceValueTable({
  number,
  highlightPlace,
}: {
  number: number;
  highlightPlace?: Place;
}) {
  if (!Number.isInteger(number) || number < 10 || number > 9999) return null;

  const digitChars = String(number).split('');
  const columns = PLACES.slice(PLACES.length - digitChars.length).map((place, index) => ({
    ...place,
    digit: Number(digitChars[index]),
  }));

  const activePlace =
    highlightPlace && columns.some((column) => column.key === highlightPlace)
      ? highlightPlace
      : null;
  const activeLabel = activePlace
    ? columns.find((column) => column.key === activePlace)?.label
    : null;

  return (
    <figure style={shellStyle}>
      <table style={tableStyle}>
        <caption style={captionStyle}>Place value in {number}</caption>
        <thead>
          <tr>
            {columns.map((column, index) => {
              const highlighted = column.key === activePlace;
              return (
                <th
                  key={column.key}
                  scope="col"
                  style={{
                    ...headCellStyle,
                    ...(index > 0 ? { borderLeft: '1px solid var(--line)' } : null),
                    ...(highlighted ? highlightedCellStyle : null),
                  }}
                >
                  {column.label}
                  {highlighted ? <span style={visuallyHidden}> (highlighted place)</span> : null}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row" style={visuallyHidden}>Digit</th>
            {columns.map((column, index) => {
              const highlighted = column.key === activePlace;
              return (
                <td
                  key={column.key}
                  style={{
                    ...digitCellStyle,
                    ...(index > 0 ? { borderLeft: '1px solid var(--line)' } : null),
                    ...(highlighted ? highlightedCellStyle : null),
                  }}
                >
                  {column.digit}
                </td>
              );
            })}
          </tr>
          <tr>
            <th scope="row" style={visuallyHidden}>Place value</th>
            {columns.map((column, index) => {
              const highlighted = column.key === activePlace;
              return (
                <td
                  key={column.key}
                  style={{
                    ...valueCellStyle,
                    ...(index > 0 ? { borderLeft: '1px solid var(--line)' } : null),
                    ...(highlighted ? highlightedCellStyle : null),
                  }}
                >
                  {column.digit * column.unit}
                </td>
              );
            })}
          </tr>
        </tbody>
      </table>
      {activeLabel ? (
        <p style={legendStyle}>
          <span aria-hidden="true" style={legendSwatchStyle} />
          <span>{activeLabel} place is highlighted.</span>
        </p>
      ) : null}
    </figure>
  );
}
