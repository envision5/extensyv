import { describe, expect, it } from 'vitest'
import {
  answeredCount, chosen, moduleProgress, nameMatches, nextSigner, nextStep, normalizeName, outcomeTone, parsePoints, previewPercent,
  share, toggleAnswer, toggleChoice, turnout,
} from './followups'
import type { Course, CourseAttempt, SignatureRequest } from '../types'
describe('toggleChoice', () => {
  it('replaces the choice in a single poll and clears it when tapped again', () => {
    expect(toggleChoice({ kind: 'single', max_choices: 1 }, [], 'a')).toEqual(['a'])
    expect(toggleChoice({ kind: 'single', max_choices: 1 }, ['a'], 'b')).toEqual(['b'])
    expect(toggleChoice({ kind: 'approval', max_choices: 1 }, ['yes'], 'yes')).toEqual([])
  })
  it('lets a multi poll add and remove choices up to its limit', () => {
    const poll = { kind: 'multi', max_choices: 2 } as const
    expect(toggleChoice(poll, ['a'], 'b')).toEqual(['a', 'b'])
    expect(toggleChoice(poll, ['a', 'b'], 'c')).toEqual(['a', 'b'])
    expect(toggleChoice(poll, ['a', 'b'], 'a')).toEqual(['b'])
  })
})
describe('poll results', () => {
  it('reads shares, turnout and the chosen labels', () => {
    expect(share({ percent: { a: 66.7 } }, 'a')).toBe(66.7)
    expect(share({ percent: {} }, 'x')).toBe(0)
    expect(turnout({ voted: 1, voters: 3 })).toEqual({ voted: 1, voters: 3, pct: 33 })
    expect(turnout({ voted: 0, voters: 0 }).pct).toBe(0)
    const options = [{ id: 'a', label: 'Tuesday' }, { id: 'b', label: 'Friday' }, { id: 'c', label: 'Monday' }]
    expect(chosen({ options }, { winner: 'b', selected: [] })).toEqual(['Friday'])
    expect(chosen({ options }, { winner: null, selected: ['c', 'a'] })).toEqual(['Tuesday', 'Monday'])
    expect(chosen({ options }, null)).toEqual([])
  })
  it('colours a tie as a warning, never as a result', () => {
    expect(outcomeTone('winner')).toBe('success')
    expect(outcomeTone('rejected')).toBe('danger')
    expect(outcomeTone('tie')).toBe('warning')
    expect(outcomeTone('no_quorum')).toBe('warning')
  })
})
describe('courses', () => {
  const mods = [{ id: 'm1', title: 'a', body: '', minutes: 1 }, { id: 'm2', title: 'b', body: '', minutes: 1 }]
  it('counts module progress', () => {
    expect(moduleProgress({ modules: mods }, ['m1'])).toEqual({ done: 1, total: 2, pct: 50 })
    expect(moduleProgress({ modules: [] }, [])).toEqual({ done: 0, total: 0, pct: 0 })
  })
  it('holds one option for single and true/false questions and toggles for multi', () => {
    expect(toggleAnswer({ type: 'single' }, ['a'], 'b')).toEqual(['b'])
    expect(toggleAnswer({ type: 'true_false' }, ['true'], 'false')).toEqual(['false'])
    expect(toggleAnswer({ type: 'multi' }, ['a'], 'b')).toEqual(['a', 'b'])
    expect(toggleAnswer({ type: 'multi' }, ['a', 'b'], 'a')).toEqual(['b'])
  })
  it('does not count a blank free-text answer as answered', () => {
    const qs = [{ id: 'q1', type: 'single' as const }, { id: 'q2', type: 'short' as const }, { id: 'q3', type: 'multi' as const }]
    expect(answeredCount(qs, { q1: ['a'], q2: '   ', q3: [] })).toBe(1)
    expect(answeredCount(qs, { q1: ['a'], q2: 'text', q3: ['b'] })).toBe(3)
  })
  it('accepts grader points only between zero and the question\'s points', () => {
    expect(parsePoints('2.5', 3)).toBe(2.5)
    expect(parsePoints('0', 3)).toBe(0)
    expect(parsePoints('', 3)).toBeNull()
    expect(parsePoints('4', 3)).toBeNull()
    expect(parsePoints('-1', 3)).toBeNull()
    expect(parsePoints('abc', 3)).toBeNull()
  })
  it('previews the percent the server will compute once every free-text question is graded', () => {
    const attempt = { max_points: 7, questions: [
      { question_id: 'q1', points: 1, max: 1, answer: ['a'] }, { question_id: 'q2', points: 2, max: 2, answer: ['a'] },
      { question_id: 'q3', points: 1, max: 1, answer: ['a'] }, { question_id: 'q4', points: null, max: 3, answer: 'text' },
    ] } as unknown as CourseAttempt
    expect(previewPercent(attempt, {})).toBeNull()
    expect(previewPercent(attempt, { q4: 2.5 })).toBe(92.9)
    expect(previewPercent({ ...attempt, max_points: 0 }, { q4: 1 })).toBeNull()
  })
  it('names the learner\'s next step', () => {
    const c = (status: string, can: boolean, course = 'published') =>
      ({ status: course, mine: { status, can_attempt: can } }) as unknown as Course
    expect(nextStep({ status: 'published', mine: null } as unknown as Course)).toBe('none')
    expect(nextStep(c('in_progress', false))).toBe('read')
    expect(nextStep(c('in_progress', true))).toBe('quiz')
    expect(nextStep(c('awaiting_grade', false))).toBe('wait')
    expect(nextStep(c('passed', false))).toBe('done')
    expect(nextStep(c('failed', false))).toBe('closed')
    expect(nextStep(c('assigned', true, 'closed'))).toBe('closed')
  })
})
describe('signatures', () => {
  it('compares names the way the server does', () => {
    expect(normalizeName('  Bob   RIVERA ')).toBe('bob rivera')
    expect(nameMatches('bob rivera', 'Bob Rivera')).toBe(true)
    expect(nameMatches('Robert Rivera', 'Bob Rivera')).toBe(false)
    expect(nameMatches('   ', '')).toBe(false)
    expect(nameMatches('José Núñez', 'Jose\u0301 Nu\u0301n\u0303ez')).toBe(true) // composed and decomposed forms are one name
  })
  it('finds the signer a request waits for', () => {
    const r = (status: string, states: string[]) => ({ status, signers: states.map((s, i) => ({ user_id: `u${i}`, state: s })) }) as unknown as SignatureRequest
    expect(nextSigner(r('open', ['signed', 'pending', 'queued']))?.user_id).toBe('u1')
    expect(nextSigner(r('completed', ['signed']))).toBeNull()
    expect(nextSigner(r('open', ['signed']))).toBeNull()
  })
})
