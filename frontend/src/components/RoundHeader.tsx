import { ROUND_NAMES } from '../lib/format'

export default function RoundHeader({ iteration, round, showIteration }: { iteration: number; round: number; showIteration: boolean }) {
  const name = round < 0 ? 'Notes' : ROUND_NAMES[round] ?? `Round ${round}`
  return (
    <div className="flex items-center gap-4 pt-4" data-testid="round-header" id={`round-${iteration}-${round}`}>
      <h3 className="shrink-0 text-micro font-semibold uppercase tracking-[0.06em] text-muted">
        {showIteration && <>Pass {iteration} · </>}{name}
      </h3>
      <span aria-hidden className="h-px flex-1 bg-rule" />
    </div>
  )
}