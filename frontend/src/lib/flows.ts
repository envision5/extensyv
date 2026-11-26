import type { Tone } from './format'
import type { Flow, FlowStatus, FlowStep, FlowStepStatus } from '../types'
/** One place that decides how a step looks and what a person can do with it, so every screen agrees. */
export const stepTone: Record<FlowStepStatus, Tone> = {
  pending: 'neutral', ready: 'info', running: 'info', waiting: 'neutral', awaiting_human: 'warning', held: 'warning',
  done: 'success', failed: 'danger', skipped: 'neutral', cancelled: 'neutral',
}
export const flowTone: Record<FlowStatus, Tone> = {
  proposing: 'info', proposed: 'warning', active: 'info', blocked: 'danger', done: 'success', cancelled: 'neutral', rejected: 'neutral',
}
const FINISHED: FlowStepStatus[] = ['done', 'skipped']
/** How far along a flow is: finished steps out of all steps. Cancelled steps do not count as progress. */
export function progress(steps: FlowStep[]): { done: number; total: number; pct: number } {
  const done = steps.filter((s) => FINISHED.includes(s.status)).length
  return { done, total: steps.length, pct: steps.length ? Math.round((done / steps.length) * 100) : 0 }
}
/** Steps that open a built-in follow-up (a poll, a course with grading, a signature request). */
export const FOLLOWUP_KINDS: FlowStep['kind'][] = ['poll', 'course', 'signature']
export const isFollowUpStep = (s: Pick<FlowStep, 'kind'>): boolean => FOLLOWUP_KINDS.includes(s.kind)
export type StepAction =
  | { kind: 'answer'; answers: ('done' | 'approve' | 'reject' | 'yes' | 'no')[] }
  | { kind: 'release'; actions: ('approve' | 'did_it' | 'reject')[] }
  | { kind: 'retry' }
/** The buttons a person gets on a step. `can_act` comes from the server (it knows roles and holds). */
export function stepActions(s: FlowStep, canSteer: boolean): StepAction[] {
  const out: StepAction[] = []
  if (s.status === 'awaiting_human' && s.can_act && !isFollowUpStep(s)) {  // a poll, course or signature is done on its own screen
    out.push({ kind: 'answer', answers: s.kind === 'approval' ? ['approve', 'reject'] : s.kind === 'check' ? ['yes', 'no'] : ['done'] })
  }
  if (s.status === 'held' && s.can_act && s.hold) {
    const actions: ('approve' | 'did_it' | 'reject')[] = []
    if (s.hold.modes.includes('human_authorizes')) actions.push('approve')
    if (s.hold.modes.includes('human_does')) actions.push('did_it')
    actions.push('reject')
    out.push({ kind: 'release', actions })
  }
  if ((s.status === 'failed' || s.status === 'cancelled') && canSteer) out.push({ kind: 'retry' })
  return out
}
/** The first steps nobody has finished: what the flow is waiting on right now. */
export function waitingOn(flow: Flow): FlowStep[] {
  return flow.steps.filter((s) => s.status === 'awaiting_human' || s.status === 'held' || s.status === 'failed')
}
/** Short form of a ledger hash, for showing which event authorized a flow. */
export const shortHash = (h: string) => (h ? `${h.slice(0, 8)}…${h.slice(-4)}` : '')
