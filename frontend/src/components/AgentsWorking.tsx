import { useEffect, useState } from 'react'
import { useWorkingAgents } from '../api/agentWork'
import { STATION_LABEL, duration } from '../lib/agentSteps'
import { StepLine } from './AgentTrace'
import { Avatar } from './ui'

/** Live cards for the agents working on one decision right now: who, what for, how long, latest steps. */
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
    <div className="space-y-2" data-testid="agents-working" aria-live="polite">
      {agents.map((w) => (
        <div key={w.key} className="flex gap-3" data-testid={`working-${w.user_id}`}>
          <Avatar name={nameOf(w.user_id)} agent />
          <div className="min-w-0 flex-1 rounded-xl border border-dashed border-slate-300 bg-white/70 px-3.5 py-2.5">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="h-2 w-2 animate-pulse rounded-full bg-indigo-500" />
              <span className="font-semibold text-slate-900">{nameOf(w.user_id)}'s agent</span>
              <span className="text-slate-500">is {STATION_LABEL[w.station] ?? w.station}</span>
              <span className="ml-auto tabular-nums text-slate-400" data-testid="working-elapsed">{duration((now - w.started_at) / 1000)}</span>
            </div>
            {w.steps.length > 0 && (
              <ol className="mt-1.5 space-y-0.5">{w.steps.map((s, i) => <StepLine key={i} step={s} showTime={false} />)}</ol>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}
