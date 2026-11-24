import { useSyncExternalStore } from 'react'
import type { AgentStation, AgentStep } from '../types'
import type { LiveEvent } from './ws'

/** Steps kept per working agent: the live panel shows only the latest few. */
export const LIVE_STEPS = 5

export interface WorkingAgent {
  key: string
  decision_id: string
  user_id: string
  station: AgentStation
  /** client clock (ms) when the start event arrived */
  started_at: number
  steps: AgentStep[]
}

/** Agents that are working right now, fed by agent_working / agent_step pushes on the existing socket. */
let working: WorkingAgent[] = []
const subs = new Set<() => void>()
const set = (next: WorkingAgent[]) => {
  working = next
  subs.forEach((f) => f())
}

const keyOf = (decision: string, user: string, station: string) => `${decision}|${user}|${station}`

/** Apply one pushed event. Returns true when the event was an agent event. */
export function applyAgentEvent(e: LiveEvent, now: number = Date.now()): boolean {
  if (e.type !== 'agent_working' && e.type !== 'agent_step') return false
  if (!e.decision_id || !e.user_id || !e.station) return true
  const key = keyOf(e.decision_id, e.user_id, e.station)
  const existing = working.find((w) => w.key === key)
  if (e.type === 'agent_working') {
    if (e.state === 'end') {
      if (existing) set(working.filter((w) => w.key !== key))
    } else if (e.state === 'start') {
      const fresh: WorkingAgent = { key, decision_id: e.decision_id, user_id: e.user_id, station: e.station, started_at: now, steps: [] }
      set(existing ? working.map((w) => (w.key === key ? fresh : w)) : [...working, fresh])
    }
    return true
  }
  if (!e.step) return true
  // A step without a start we saw (e.g. the page loaded mid-run): show the agent from here on.
  const base: WorkingAgent = existing ?? {
    key, decision_id: e.decision_id, user_id: e.user_id, station: e.station, started_at: now - (e.step.t ?? 0) * 1000, steps: [],
  }
  const next = { ...base, steps: [...base.steps, e.step].slice(-LIVE_STEPS) }
  set(existing ? working.map((w) => (w.key === key ? next : w)) : [...working, next])
  return true
}

/** Forget everything, e.g. when the socket drops and end events may have been missed. */
export function resetWorkingAgents() {
  if (working.length) set([])
}

export function getWorkingAgents(): WorkingAgent[] {
  return working
}

const subscribe = (cb: () => void) => {
  subs.add(cb)
  return () => { subs.delete(cb) }
}

/** All working agents; filter by decision in the caller (keeps the snapshot stable for useSyncExternalStore). */
export function useWorkingAgents(): WorkingAgent[] {
  return useSyncExternalStore(subscribe, getWorkingAgents)
}
