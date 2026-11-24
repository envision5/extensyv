import { ROUND_NAMES } from '../lib/format'

export default function RoundHeader({ iteration, round, showIteration }: { iteration: number; round: number; showIteration: boolean }) {
  const name = round < 0 ? 'Notes' : ROUND_NAMES[round] ?? `Round ${round}`
  return (
    <div className="flex items-center gap-3 py-1" data-testid="round-header">
      <span className="h-px flex-1 bg-slate-200" />
      <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {showIteration && <>Pass {iteration} · </>}{name}
      </span>
      <span className="h-px flex-1 bg-slate-200" />
    </div>
  )
}