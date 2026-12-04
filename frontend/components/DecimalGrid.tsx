// Accessible tenths-and-hundredths decimal grid (FOUND-04C) — a static,
// lesson-only visual for a fixed fraction of a whole. Not an interactive
// widget: it renders from validated props and nothing else.
//
// One whole, split into ten equal parts in a single row for tenths
// (denominator = 10) or into 100 equal parts (10 columns x 10 rows) for
// hundredths (denominator = 100). The first `numerator` parts are shaded in
// reading order (left to right, top to bottom for hundredths). Every shaded
// part also carries a diagonal mark, so the shading never relies on color
// alone. No animated or interactive controls.

import { useId } from 'react';

type DecimalGridProps = {
  numerator: number;
  denominator: number;
};

const COLS = 10;
const ROWS_TENTHS = 1;
const ROWS_HUNDRETHS = 10;
const CELL = 10; // viewBox units per cell (both axes)
const VIEW_W = COLS * CELL; // 100
const VIEW_H_TENTHS = ROWS_TENTHS * CELL; // 10
const VIEW_H_HUNDRETHS = ROWS_HUNDRETHS * CELL; // 100

function viewBoxFor(denominator: number) {
  return `0 0 ${VIEW_W} ${denominator === 10 ? VIEW_H_TENTHS : VIEW_H_HUNDRETHS}`;
}

function captionDecimals(denominator: number) {
  return denominator === 10 ? 1 : 2;
}

export default function DecimalGrid(props: DecimalGridProps | null | undefined) {
  const { numerator, denominator } = props ?? { numerator: Number.NaN, denominator: Number.NaN };
  const reactId = useId();

  if (
    typeof numerator !== 'number' || !Number.isFinite(numerator) || !Number.isInteger(numerator) ||
    typeof denominator !== 'number' || !Number.isFinite(denominator) || !Number.isInteger(denominator) ||
    (denominator !== 10 && denominator !== 100) ||
    numerator < 1 ||
    numerator >= denominator
  ) return null;

  const viewH = denominator === 10 ? VIEW_H_TENTHS : VIEW_H_HUNDRETHS;

  const titleId = `${reactId}-title`;
  const descId = `${reactId}-description`;

  const decimal = (numerator / denominator).toFixed(captionDecimals(denominator));
  const captionText = `${numerator}/${denominator} = ${decimal}`;

  const titleText = `${numerator} of ${denominator} equal parts`;
  const descText =
    denominator === 10
      ? `A single whole divided into 10 equal parts in one horizontal row. ` +
        `Reading left to right, the first ${numerator} parts are shaded, and each shaded part also carries a diagonal mark. ` +
        `${captionText}.`
      : `A single whole divided into 100 equal parts, 10 columns by 10 rows. ` +
        `Reading left to right and top to bottom, the first ${numerator} parts are shaded, ` +
        `and each shaded part also carries a diagonal mark. ${captionText}.`;

  const shaded = Array.from({ length: numerator }, (_, index) => {
    const col = index % COLS;
    const row = Math.floor(index / COLS);
    const x = col * CELL;
    const y = row * CELL;
    return { index, x, y };
  });

  const internalVerticalLines = Array.from(
    { length: COLS - 1 },
    (_, i) => (i + 1) * CELL,
  );
  const internalHorizontalLines =
    denominator === 10
      ? []
      : Array.from({ length: ROWS_HUNDRETHS - 1 }, (_, i) => (i + 1) * CELL);

  return (
    <figure style={{ margin: 0, width: '100%', minWidth: 0, maxWidth: 440 }}>
      <svg
        role="img"
        aria-labelledby={`${titleId} ${descId}`}
        viewBox={viewBoxFor(denominator)}
        focusable="false"
        style={{ display: 'block', width: '100%', height: 'auto' }}
      >
        <title id={titleId}>{titleText}</title>
        <desc id={descId}>{descText}</desc>

        {/* whole background (unshaded parts) */}
        <rect
          x={0}
          y={0}
          width={VIEW_W}
          height={viewH}
          fill="var(--panel)"
        />

        {/* shaded parts (accent) with a diagonal non-color cue */}
        {shaded.map(({ index, x, y }) => (
          <g key={index}>
            <rect x={x} y={y} width={CELL} height={CELL} fill="var(--accent)" />
            <line
              x1={x + 2.5}
              y1={y + CELL - 2.5}
              x2={x + CELL - 2.5}
              y2={y + 2.5}
              stroke="var(--panel)"
              strokeWidth={1.8}
              strokeLinecap="round"
            />
          </g>
        ))}

        {/* equal-part outlines (thin) */}
        {internalVerticalLines.map((x) => (
          <line
            key={`v-${x}`}
            x1={x}
            y1={0}
            x2={x}
            y2={viewH}
            stroke="var(--line)"
            strokeWidth={1}
          />
        ))}
        {internalHorizontalLines.map((y) => (
          <line
            key={`h-${y}`}
            x1={0}
            y1={y}
            x2={VIEW_W}
            y2={y}
            stroke="var(--line)"
            strokeWidth={1}
          />
        ))}

        {/* clear whole boundary */}
        <rect
          x={0}
          y={0}
          width={VIEW_W}
          height={viewH}
          fill="none"
          stroke="var(--ink)"
          strokeWidth={2.5}
        />
      </svg>
      <figcaption
        style={{
          margin: 0,
          marginTop: 6,
          textAlign: 'center',
          fontSize: 13,
          fontWeight: 600,
          lineHeight: 1.4,
          fontVariantNumeric: 'tabular-nums',
          color: 'var(--ink)',
        }}
      >
        {captionText}
      </figcaption>
    </figure>
  );
}
