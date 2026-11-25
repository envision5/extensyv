import { useTranslation } from 'react-i18next'
import { Check } from 'lucide-react'
import type { WorkingAgent } from '../api/agentWork'
import type { Decision, Message } from '../types'
import { GlyphMark, Tooltip, cn } from './ui'

export const ROUND_KEYS = ['sealed', 'reveal', 'evidence', 'objections', 'revision', 'card'] as const

const STATION_ROUND: Record<string, number> = { proposal: 1, evidence: 2, objection: 3 }

/** Where the latest pass stands: 0..4 for the rounds, 5 once a card is out or the decision is closed. */
export function currentStep(d: Decision, messages: Message[]): number {
  if (d.phase === 'awaiting_human' || d.status === 'decided' || d.status === 'failed' || d.status === 'escalated') return 5
  const pass = messages.filter((m) => m.iteration === d.iteration && m.kind !== 'directive')
  const last = pass.length ? Math.max(...pass.map((m) => m.round)) : 0
  return Math.min(Math.max(last, 0), 4)
}

export type StepState = 'done' | 'current' | 'skipped' | 'todo'
export interface RailStep { key: string; name: string; hint: string; state: StepState; agents: { key: string; user_id: string }[] }

/** The stepper itself, one slim row: numbered markers with their labels inline; working agents pulse beside their round. */
export function Rail({ steps, title, nameOf }: { steps: RailStep[]; title: string; nameOf: (uid: string) => string }) {
  const { t } = useTranslation()
  const cur = steps.find((s) => s.state === 'current') ?? steps.filter((s) => s.state === 'done').pop()
  return (
    <div className="flex items-center gap-3 border-b border-border bg-panel/95 px-3 py-1.5 backdrop-blur" data-testid="round-track">
      <span className="shrink-0 text-xs text-muted max-xl:hidden">{title}</span>
      <ol aria-label={t('room.rounds')} className="scrollbar-none flex min-w-0 flex-1 items-center overflow-x-auto">
        {steps.map((r, i) => (
          <li key={r.key} aria-current={r.state === 'current' ? 'step' : undefined} className="flex shrink-0 items-center">
            <Tooltip content={r.hint}>
              <span className="flex items-center gap-1.5 pr-1" tabIndex={-1}>
                <span
                  aria-hidden
                  className={cn(
                    'inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border text-[9px] font-medium tabular-nums',
                    r.state === 'done' && 'border-fg bg-fg text-bg',
                    r.state === 'current' && 'border-fg text-fg ring-2 ring-fg/15',
                    r.state === 'skipped' && 'border-dashed border-border-strong text-faint',
                    r.state === 'todo' && 'border-border-strong text-faint',
                  )}
                >
                  {r.state === 'done' ? <Check className="h-2.5 w-2.5" strokeWidth={3} /> : i}
                </span>
                <span className={cn(
                  'text-xs whitespace-nowrap',
                  r.state === 'current' ? 'font-medium text-fg' : r.state === 'done' ? 'text-fg' : 'text-faint',
                  r.state === 'skipped' && 'line-through',
                )}>
                  {r.name}
                  <span className="sr-only">{r.state === 'done' ? `, ${t('room.state.done')}` : r.state === 'current' ? `, ${t('room.state.current')}` : r.state === 'skipped' ? `, ${t('room.state.skipped')}` : ''}</span>
                </span>
                {r.agents.length > 0 && (
                  <span className="flex gap-0.5">
                    {r.agents.map((w) => (
                      <span key={w.key} className="inline-flex motion-safe:animate-pulse-dot"><GlyphMark userId={w.user_id} size={8} title={t('room.agentWorking', { name: nameOf(w.user_id) })} /></span>
                    ))}
                  </span>
                )}
              </span>
            </Tooltip>
            {i < steps.length - 1 && <span aria-hidden className={cn('mx-1 h-px w-3 xl:w-5', r.state === 'done' || r.state === 'skipped' ? 'bg-fg/50' : 'bg-border')} />}
          </li>
        ))}
      </ol>
      {cur && <span aria-live="polite" className="hidden max-w-[16rem] shrink-0 truncate text-xs text-muted 2xl:inline">{cur.hint}</span>}
    </div>
  )
}

/** The deliberation as a compact stepper: Sealed · Reveal · Evidence · Objections · Revision · Card. Completed rounds
 * are checked, skipped ones struck through, and the agents working right now pulse beside their round. */
export default function RoundRail({ decision, messages, working, nameOf }: {
  decision: Decision; messages: Message[]; working: WorkingAgent[]; nameOf: (uid: string) => string
}) {
  const { t } = useTranslation()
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
  const steps: RailStep[] = ROUND_KEYS.map((k, i) => ({
    key: k, name: t(`room.rail.${k}`), hint: t(`room.rail.${k}Hint`), state: stateOf(i),
    agents: working.filter((w) => w.decision_id === decision.id && STATION_ROUND[w.station] === i),
  }))
  return <Rail steps={steps} title={pass > 1 ? t('room.passN', { n: pass }) : t('room.deliberation')} nameOf={nameOf} />
}
