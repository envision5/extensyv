import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useWorkingAgents } from '../api/agentWork'
import { STATION_LABEL, duration } from '../lib/agentSteps'
import { StepLine } from './AgentTrace'
import { Avatar } from './ui'

/** A clock that ticks once a second while `on`. */
export function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!on) return
    setNow(Date.now())
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [on])
  return now
}

/** Live entries for the agents working on one decision right now: who, what for, how long, the latest steps. */
export default function AgentsWorking({ decisionId, nameOf }: { decisionId: string; nameOf: (uid: string) => string }) {
  const { t } = useTranslation()
  const agents = useWorkingAgents().filter((w) => w.decision_id === decisionId)
  const busy = agents.length > 0
  const now = useNow(busy)
  if (!busy) return null
  return (
    <section className="space-y-2" data-testid="agents-working" aria-live="polite" aria-label={t('agent.working')}>
      {agents.map((w) => (
        <div key={w.key} className="flex gap-3 rounded-lg border border-dashed border-border-strong px-3 py-2.5" data-testid={`working-${w.user_id}`}>
          <Avatar name={nameOf(w.user_id)} agent userId={w.user_id} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
              <span className="font-medium text-fg">{t('agent.of', { name: nameOf(w.user_id) })}</span>
              <span className="inline-flex items-center gap-1.5 text-muted">
                <span aria-hidden className="h-1.5 w-1.5 self-center rounded-full bg-info motion-safe:animate-pulse-dot" />
                {t('agent.isDoing', { what: STATION_LABEL[w.station] ?? w.station })}
              </span>
              <span className="ml-auto font-mono text-xs text-faint tabular-nums" data-testid="working-elapsed">{duration((now - w.started_at) / 1000)}</span>
            </div>
            {w.steps.length > 0 && (
              <ol className="mt-1.5 ml-1.5 space-y-0.5 border-l border-border pl-3">{w.steps.map((s, i) => <StepLine key={i} step={s} showTime={false} />)}</ol>
            )}
          </div>
        </div>
      ))}
    </section>
  )
}
