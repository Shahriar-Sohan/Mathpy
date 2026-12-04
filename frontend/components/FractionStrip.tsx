// Accessible equal-parts fraction strip (FOUND-01C) — a restrained visual
// for foundation lesson/practice worked examples. Not an interactive widget:
// it renders a fixed fraction from validated props and nothing else.

const CELL = 64;
const HEIGHT = 64;
const PAD = 4; // room for the outer outline stroke inside the viewBox

const label = (numerator: number, denominator: number) =>
  `One strip split into ${denominator} equal parts; ${numerator} shaded.`;

export default function FractionStrip({ numerator, denominator }: { numerator: number; denominator: number }) {
  if (!Number.isFinite(numerator) || !Number.isFinite(denominator)) return null;
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)) return null;
  if (denominator < 2 || denominator > 12) return null;
  if (numerator < 0 || numerator > denominator) return null;

  const W = denominator * CELL;
  const viewW = W + PAD * 2;
  const viewH = HEIGHT + PAD * 2;
  const stripX = PAD;
  const stripY = PAD;

  return (
    <figure style={{ margin: 0 }}>
      <svg
        role="img"
        aria-label={label(numerator, denominator)}
        viewBox={`0 0 ${viewW} ${viewH}`}
        style={{ display: 'block', width: '100%', height: 'auto' }}
      >
        {/* strip background (unshaded cells) */}
        <rect
          x={stripX}
          y={stripY}
          width={W}
          height={HEIGHT}
          fill="var(--panel-2)"
        />

        {/* shaded cells + diagonal mark, so shade is never color-only */}
        {Array.from({ length: numerator }, (_, i) => {
          const x = stripX + i * CELL;
          return (
            <g key={i}>
              <rect x={x} y={stripY} width={CELL} height={HEIGHT} fill="var(--accent)" />
              <line
                x1={x + 12}
                y1={stripY + HEIGHT - 12}
                x2={x + CELL - 12}
                y2={stripY + 12}
                stroke="var(--panel-2)"
                strokeWidth={6}
                strokeLinecap="round"
              />
            </g>
          );
        })}

        {/* equal-cell outlines */}
        {Array.from({ length: denominator - 1 }, (_, i) => {
          const x = stripX + (i + 1) * CELL;
          return (
            <line
              key={i}
              x1={x}
              y1={stripY}
              x2={x}
              y2={stripY + HEIGHT}
              stroke="var(--ink)"
              strokeWidth={3}
            />
          );
        })}

        {/* outer outline */}
        <rect
          x={stripX}
          y={stripY}
          width={W}
          height={HEIGHT}
          fill="none"
          stroke="var(--ink)"
          strokeWidth={4}
        />
      </svg>
    </figure>
  );
}
