import { useEffect, useState } from 'react'
import { useWorkingAgents } from '../api/agentWork'
import { STATION_LABEL, duration } from '../lib/agentSteps'
import { StepLine } from './AgentTrace'
import { Avatar } from './ui'

/** Live entries for the agents working on one decision right now: who, what for, how long, latest steps. */
export default function AgentsWorking({ decisionId, nameOf }: { decisionId: string; nameOf: (uid: string) => string }) {
  const agents = useWorkingAgents().filter((w) => w.decision_id === decisionId)
  const [now, setNow] = useState(() => Date.now())
  const busy = agents.length > 0
  useEffect(() => {
    if (!busy) return
    setNow(Date.now())
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [busy])
  if (!busy) return null
  return (
    <section className="space-y-4 border-t border-dashed border-line pt-4" data-testid="agents-working" aria-live="polite" aria-label="Agents working">
      {agents.map((w) => (
        <div key={w.key} className="flex gap-4" data-testid={`working-${w.user_id}`}>
          <Avatar name={nameOf(w.user_id)} agent />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline gap-x-2 text-caption">
              <span aria-hidden className="h-2 w-2 self-center rounded-full bg-accent motion-safe:animate-pulse" />
              <span className="font-semibold text-ink">{nameOf(w.user_id)}'s agent</span>
              <span className="text-muted">is {STATION_LABEL[w.station] ?? w.station}</span>
              <span className="ml-auto text-muted tabular-nums" data-testid="working-elapsed">{duration((now - w.started_at) / 1000)}</span>
            </div>
            {w.steps.length > 0 && (
              <ol className="mt-1 space-y-1">{w.steps.map((s, i) => <StepLine key={i} step={s} showTime={false} />)}</ol>
            )}
          </div>
        </div>
      ))}
    </section>
  )
}