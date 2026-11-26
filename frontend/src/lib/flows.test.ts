import { describe, expect, it } from 'vitest'
import { isFollowUpStep, progress, shortHash, stepActions, waitingOn } from './flows'
import type { Flow, FlowStep } from '../types'
const step = (over: Partial<FlowStep>): FlowStep => ({
  id: 's', flow_id: 'f', key: 'k', kind: 'action_item', title: 'T', owner_id: 'alice', owner_name: 'Alice', depends_on: [],
  status: 'pending', locked: false, due_at: null, attempts: 0, last_error: null, output: {}, params: {}, hold: null,
  overdue: false, can_act: false, started_at: null, finished_at: null, ...over,
})
describe('flow helpers', () => {
  it('counts done and skipped steps as progress, and cancelled ones as not', () => {
    const p = progress([step({ status: 'done' }), step({ status: 'skipped' }), step({ status: 'cancelled' }), step({ status: 'pending' })])
    expect(p).toEqual({ done: 2, total: 4, pct: 50 })
    expect(progress([])).toEqual({ done: 0, total: 0, pct: 0 })
  })
  it('offers a person the answers their kind of step takes, only when the server says they can act', () => {
    expect(stepActions(step({ status: 'awaiting_human', kind: 'approval', can_act: true }), false)).toEqual([{ kind: 'answer', answers: ['approve', 'reject'] }])
    expect(stepActions(step({ status: 'awaiting_human', kind: 'check', can_act: true }), false)).toEqual([{ kind: 'answer', answers: ['yes', 'no'] }])
    expect(stepActions(step({ status: 'awaiting_human', can_act: true }), false)).toEqual([{ kind: 'answer', answers: ['done'] }])
    expect(stepActions(step({ status: 'awaiting_human', can_act: false }), true)).toEqual([])
  })
  it('offers approval of a held step only where the class allows software to act, and never hides "I did it"', () => {
    const hold = (modes: ('human_does' | 'human_authorizes')[]) => ({ classes: ['x'], modes, approvers: ['alice'], approved: false, human: false })
    expect(stepActions(step({ status: 'held', can_act: true, hold: hold(['human_does']) }), false))
      .toEqual([{ kind: 'release', actions: ['did_it', 'reject'] }])
    expect(stepActions(step({ status: 'held', can_act: true, hold: hold(['human_does', 'human_authorizes']) }), false))
      .toEqual([{ kind: 'release', actions: ['approve', 'did_it', 'reject'] }])
    expect(stepActions(step({ status: 'held', can_act: false, hold: hold(['human_does']) }), true)).toEqual([])
  })
  it('gives no answer button to a poll, course or signature step: people do those on their own screens', () => {
    for (const kind of ['poll', 'course', 'signature'] as const) {
      expect(isFollowUpStep({ kind })).toBe(true)
      expect(stepActions(step({ status: 'awaiting_human', kind, can_act: true }), true)).toEqual([])
    }
    expect(isFollowUpStep({ kind: 'approval' })).toBe(false)
  })
  it('lets only the owner or decider retry a failed step', () => {
    expect(stepActions(step({ status: 'failed' }), true)).toEqual([{ kind: 'retry' }])
    expect(stepActions(step({ status: 'failed' }), false)).toEqual([])
  })
  it('names what a flow is waiting on', () => {
    const flow = { steps: [step({ key: 'a', status: 'done' }), step({ key: 'b', status: 'held' }), step({ key: 'c', status: 'failed' }), step({ key: 'd' })] } as Flow
    expect(waitingOn(flow).map((s) => s.key)).toEqual(['b', 'c'])
  })
  it('shortens a hash', () => {
    expect(shortHash('0123456789abcdef0123456789abcdef')).toBe('01234567…cdef')
    expect(shortHash('')).toBe('')
  })
})
