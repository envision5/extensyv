import { Check } from 'lucide-react'
import type { WorkingAgent } from '../api/agentWork'
import type { Decision, Message } from '../types'
import { GlyphMark, Tooltip, cn } from './ui'

export const ROUNDS = [
  { code: 'R0', name: 'Sealed', hint: 'Mandates locked and sealed' },
  { code: 'R1', name: 'Reveal', hint: 'Each agent states its position' },
  { code: 'R2', name: 'Evidence', hint: 'Agents bring facts for and against' },
  { code: 'R3', name: 'Objections', hint: 'The strongest objections are raised' },
  { code: 'R4', name: 'Revision', hint: 'Positions are revised' },
  { code: '', name: 'Card', hint: 'One card goes to the decider' },
]
const STATION_ROUND: Record<string, number> = { proposal: 1, evidence: 2, objection: 3 }

/** Where the latest pass stands: 0..4 for the rounds, 5 once a card is out or the decision is closed. */
export function currentStep(d: Decision, messages: Message[]): number {
  if (d.phase === 'awaiting_human' || d.status === 'decided' || d.status === 'failed' || d.status === 'escalated') return 5
  const pass = messages.filter((m) => m.iteration === d.iteration && m.kind !== 'directive')
  const last = pass.length ? Math.max(...pass.map((m) => m.round)) : 0
  return Math.min(Math.max(last, 0), 4)
}

type StepState = 'done' | 'current' | 'skipped' | 'todo'

/** The deliberation as a compact stepper: Sealed · Reveal · Evidence · Objections · Revision · Card. Completed rounds
 * are checked, skipped ones struck through, and the agents working right now sit as glyph dots under their round. */
export default function RoundRail({ decision, messages, working, nameOf }: {
  decision: Decision; messages: Message[]; working: WorkingAgent[]; nameOf: (uid: string) => string
}) {
  const step = currentStep(decision, messages)
  const pass = Math.max(decision.iteration, 1)
  const rounds = new Set(messages.filter((m) => m.iteration === decision.iteration).map((m) => m.round))
  const live = decision.phase === 'running'
  const closed = decision.status === 'decided' || decision.status === 'failed'
  const stateOf = (i: number): StepState => {
    if (i === 5) return closed ? 'done' : step === 5 ? 'current' : 'todo'
    if (i < step) return i === 0 || rounds.has(i) ? 'done' : 'skipped'
    if (i === step) return live || i === 0 ? 'current' : rounds.has(i) ? 'done' : 'current'
    return 'todo'
  }
  const at = (i: number) => working.filter((w) => w.decision_id === decision.id && STATION_ROUND[w.station] === i)
  return (
    <div className="border-b border-border bg-panel/95 px-3 py-2 backdrop-blur" data-testid="round-track">
      <div className="mb-1.5 flex items-center justify-between gap-3 text-xs text-muted">
        <span>Deliberation{pass > 1 ? ` · pass ${pass}` : ''}</span>
        <span aria-live="polite" className="truncate">{ROUNDS[step].hint}</span>
      </div>
      <ol aria-label="Rounds" className="scrollbar-none flex items-start overflow-x-auto">
        {ROUNDS.map((r, i) => {
          const s = stateOf(i)
          const agents = at(i)
          return (
            <li key={r.name} aria-current={s === 'current' ? 'step' : undefined} className="flex min-w-[4.75rem] flex-1 flex-col">
              <div className="flex items-center">
                <span
                  aria-hidden
                  className={cn(
                    'inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border text-[10px] font-medium tabular-nums',
                    s === 'done' && 'border-fg bg-fg text-bg',
                    s === 'current' && 'border-fg text-fg ring-2 ring-fg/15',
                    s === 'skipped' && 'border-dashed border-border-strong text-faint',
                    s === 'todo' && 'border-border-strong text-faint',
                  )}
                >
                  {s === 'done' ? <Check className="h-3 w-3" strokeWidth={2.5} /> : i === 5 ? '·' : i}
                </span>
                {i < ROUNDS.length - 1 && <span aria-hidden className={cn('mx-1 h-px flex-1', i < step ? 'bg-fg/50' : 'bg-border')} />}
              </div>
              <span className={cn(
                'mt-1 pr-2 text-xs whitespace-nowrap',
                s === 'current' ? 'font-medium text-fg' : s === 'done' ? 'text-fg' : 'text-faint',
                s === 'skipped' && 'line-through',
              )}>
                {r.name}
                <span className="sr-only">{s === 'done' ? ', done' : s === 'current' ? ', in progress' : s === 'skipped' ? ', skipped' : ''}</span>
              </span>
              {agents.length > 0 && (
                <span className="mt-1 flex gap-1">
                  {agents.map((w) => (
                    <Tooltip key={w.key} content={`${nameOf(w.user_id)}'s agent is working`}>
                      <span className="inline-flex motion-safe:animate-pulse-dot"><GlyphMark userId={w.user_id} size={9} title={`${nameOf(w.user_id)}'s agent working`} /></span>
                    </Tooltip>
                  ))}
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
