// Accessible signed-number line (FOUND-03C) — a restrained visual for
// foundation lesson/practice worked examples. Not an interactive widget:
// it renders a fixed signed range from validated props and nothing else.

import { useId } from 'react';

const WIDTH = 320;
const HEIGHT = 118;
const PAD_X = 36; // room for endpoint labels centered under the axis ends
const AXIS_Y = 54; // axis height in the viewBox
const MARKER_R = 6;
const MARKER_INNER_R = 2;
const STEP_LARGE_SPAN = 24; // span above this uses 5-unit ticks instead of 1-unit ticks
const ROW_Y = [AXIS_Y + 22, AXIS_Y + 39, AXIS_Y + 56]; // staggered label baselines
const LABEL_FONT = 12;

type SignedNumberLineProps = {
  minimum: number;
  maximum: number;
  points: readonly number[];
};

type Label = {
  value: number;
  text: string;
  x: number;
  w: number;
};

export default function SignedNumberLine({ minimum, maximum, points }: SignedNumberLineProps) {
  const reactId = useId();
  const titleId = `${reactId}-title`;
  const descId = `${reactId}-description`;

  if (
    typeof minimum !== 'number' || !Number.isFinite(minimum) || !Number.isInteger(minimum) ||
    typeof maximum !== 'number' || !Number.isFinite(maximum) || !Number.isInteger(maximum) ||
    minimum < -20 || maximum > 20 || minimum >= 0 || maximum <= 0
  ) return null;

  if (!Array.isArray(points) || points.length !== 2) return null;
  const [first, second] = points;
  if (
    typeof first !== 'number' || !Number.isFinite(first) || !Number.isInteger(first) ||
    typeof second !== 'number' || !Number.isFinite(second) || !Number.isInteger(second)
  ) return null;
  if (first === second) return null;
  if (first < minimum || first > maximum || second < minimum || second > maximum) return null;

  const span = maximum - minimum;
  const plotW = WIDTH - PAD_X * 2;
  const xOf = (value: number) => PAD_X + ((value - minimum) / span) * plotW;

  // Whole-number ticks. Ticks stay bounded for broad domains: beyond
  // STEP_LARGE_SPAN units, ticks mark multiples of 5 instead of every integer.
  const step = span <= STEP_LARGE_SPAN ? 1 : 5;
  const tickSet = new Set<number>([minimum, maximum, 0]);
  if (step === 1) {
    for (let v = minimum; v <= maximum; v += 1) tickSet.add(v);
  } else {
    for (let v = Math.ceil(minimum / 5) * 5; v <= maximum; v += 5) tickSet.add(v);
  }
  const ticks = [...tickSet].sort((a, b) => a - b);

  // Point markers (one per compared value). The two markers are always at
  // different heights so close points can never collide.
  const sortedPoints = [...points].sort((a, b) => a - b);
  const markers = sortedPoints.map((value, index) => {
    const x = xOf(value);
    const centerY = AXIS_Y - (22 + index * 20);
    return { value, x, centerY, stemTopY: centerY + MARKER_R };
  });

  // Visible labels. Only endpoints, zero and the compared points are labeled —
  // no intermediate tick labels. Labels are staggered across three rows so
  // close values (e.g. -7, -2 and 0 at the authored 320px width) never overlap.
  const labeledValues = new Set<number>([minimum, maximum, 0, first, second]);
  const labels: Label[] = [...labeledValues]
    .sort((a, b) => a - b)
    .map((value) => {
      const text = String(value);
      return { value, text, x: xOf(value), w: text.length * 8 + 4 };
    });

  const rows: Label[][] = [[], [], []];
  for (const label of labels) {
    let rowIndex = rows.findIndex((row) =>
      row.every((other) => Math.abs(other.x - label.x) >= (other.w + label.w) / 2 + 8),
    );
    if (rowIndex === -1) rowIndex = 0; // unreachable in practice
    rows[rowIndex].push(label);
  }

  const isPointValue = (value: number) => value === first || value === second;

  const titleText = `Number line from ${minimum} to ${maximum}`;
  const descText =
    `Negative numbers are to the left of zero and positive numbers to the right; numbers increase to the right. ` +
    `The line runs from ${minimum} to ${maximum} with whole-number ticks. ` +
    `Two values are marked: ${first} and ${second}. Zero is marked on the line.`;

  return (
    <figure style={{ margin: 0 }}>
      <svg
        role="img"
        aria-labelledby={`${titleId} ${descId}`}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        style={{ display: 'block', width: '100%', height: 'auto' }}
        focusable="false"
      >
        <title id={titleId}>{titleText}</title>
        <desc id={descId}>{descText}</desc>

        {/* axis (ink) with an arrowhead on the right — numbers increase to the right */}
        <line
          x1={PAD_X}
          y1={AXIS_Y}
          x2={WIDTH - PAD_X}
          y2={AXIS_Y}
          stroke="var(--ink)"
          strokeWidth={2.5}
          strokeLinecap="round"
        />
        <polygon
          points={`${WIDTH - PAD_X + 13},${AXIS_Y} ${WIDTH - PAD_X + 2},${AXIS_Y - 5.5} ${WIDTH - PAD_X + 2},${AXIS_Y + 5.5}`}
          fill="var(--ink)"
        />

        {/* whole-number ticks; zero is a heavier, ink-colored tick */}
        {ticks.map((tick) => {
          const x = xOf(tick);
          const isZero = tick === 0;
          return (
            <line
              key={tick}
              x1={x}
              y1={AXIS_Y}
              x2={x}
              y2={AXIS_Y + (isZero ? 11 : 7)}
              stroke={isZero ? 'var(--ink)' : 'var(--muted)'}
              strokeWidth={isZero ? 3 : 1.5}
              strokeLinecap="round"
            />
          );
        })}

        {/* compare markers: stem + outlined circle + printed value label */}
        {markers.map((marker) => (
          <g key={marker.value}>
            <line
              x1={marker.x}
              y1={AXIS_Y}
              x2={marker.x}
              y2={marker.stemTopY}
              stroke="var(--accent)"
              strokeWidth={2.5}
              strokeLinecap="round"
            />
            <circle
              cx={marker.x}
              cy={marker.centerY}
              r={MARKER_R}
              fill="var(--bg)"
              stroke="var(--accent)"
              strokeWidth={2.5}
            />
            <circle cx={marker.x} cy={marker.centerY} r={MARKER_INNER_R} fill="var(--accent)" />
          </g>
        ))}

        {/* staggered labels (endpoints, zero and the two points) */}
        {rows.flatMap((row, rowIndex) =>
          row.map((label) => {
            const emphasized = label.value === 0 || isPointValue(label.value);
            return (
              <text
                key={`${rowIndex}-${label.value}`}
                x={label.x}
                y={ROW_Y[rowIndex]}
                textAnchor="middle"
                fontSize={LABEL_FONT}
                fontFamily="inherit"
                fontWeight={emphasized ? 700 : 500}
                fill={emphasized ? 'var(--ink)' : 'var(--muted)'}
              >
                {label.text}
              </text>
            );
          }),
        )}
      </svg>
      <figcaption style={{ margin: 0, marginTop: 6, textAlign: 'center', fontSize: 12, lineHeight: 1.4, color: 'var(--muted)' }}>
        Numbers increase to the right.
      </figcaption>
    </figure>
  );
}
