import { useId } from 'react'
import { num } from '../lib/format'

/** A monthly bar chart drawn as SVG: labelled y axis (0, half, max), month labels, value on each bar. */
export default function TrendChart({ points, unit, label, height = 160, format = (v) => num(v, { maximumFractionDigits: 1 }) }: {
  points: { label: string; value: number | null }[]; unit?: string; label: string; height?: number
  format?: (v: number) => string
}) {
  const id = useId()
  const values = points.map((p) => p.value ?? 0)
  const raw = Math.max(...values, 0)
  // a round top for the axis: 1, 2, 5 × 10^n
  const pow = raw > 0 ? 10 ** Math.floor(Math.log10(raw)) : 1
  const top = raw > 0 ? ([1, 2, 5, 10].map((m) => m * pow).find((x) => x >= raw) ?? raw) : 1
  const W = 600
  const padL = 40, padB = 22, padT = 14, padR = 8
  const innerW = W - padL - padR, innerH = height - padT - padB
  const n = Math.max(points.length, 1)
  const slot = innerW / n
  const bar = Math.min(36, slot * 0.6)
  const y = (v: number) => padT + innerH - (v / top) * innerH
  const ticks = [0, top / 2, top]
  return (
    <figure className="w-full" data-testid="trend-chart">
      <svg viewBox={`0 0 ${W} ${height}`} className="h-auto w-full" role="img" aria-labelledby={`${id}-t`}>
        <title id={`${id}-t`}>{`${label}: ${points.map((p) => `${p.label} ${p.value == null ? '—' : format(p.value)}${unit ? ` ${unit}` : ''}`).join(', ')}`}</title>
        {ticks.map((tk) => (
          <g key={tk}>
            <line x1={padL} x2={W - padR} y1={y(tk)} y2={y(tk)} stroke="var(--border)" strokeWidth={1} strokeDasharray={tk === 0 ? undefined : '2 3'} />
            <text x={padL - 6} y={y(tk) + 3.5} textAnchor="end" fontSize="11" fill="var(--muted)" className="tabular-nums">{tk > 0 && tk < 1 ? num(tk, { maximumFractionDigits: 2 }) : format(tk)}</text>
          </g>
        ))}
        {unit && <text x={4} y={padT - 3} fontSize="10" fill="var(--faint)">{unit}</text>}
        {points.map((p, i) => {
          const cx = padL + slot * i + slot / 2
          const v = p.value ?? 0
          return (
            <g key={p.label}>
              {p.value != null && (
                <>
                  <rect x={cx - bar / 2} y={y(v)} width={bar} height={Math.max(0, padT + innerH - y(v))} rx={2} fill="var(--fg)" opacity={i === points.length - 1 ? 0.85 : 0.45} />
                  {v > 0 && <text x={cx} y={y(v) - 4} textAnchor="middle" fontSize="10" fill="var(--fg)" className="tabular-nums">{format(v)}</text>}
                </>
              )}
              <text x={cx} y={height - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{p.label}</text>
            </g>
          )
        })}
      </svg>
    </figure>
  )
}
