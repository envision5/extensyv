import { ROUND_NAMES } from '../lib/format'

export default function RoundHeader({ iteration, round, showIteration }: { iteration: number; round: number; showIteration: boolean }) {
  const name = round < 0 ? 'Notes' : ROUND_NAMES[round] ?? `Round ${round}`
  return (
    <div className="flex items-center gap-3 px-3 pt-3 pb-1" data-testid="round-header" id={`round-${iteration}-${round}`}>
      <h3 className="shrink-0 text-xs font-medium text-muted">
        {showIteration && <>Pass {iteration} · </>}{name}
      </h3>
      <span aria-hidden className="h-px flex-1 bg-border" />
    </div>
  )
}
