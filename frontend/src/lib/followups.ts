import type { Tone } from './format'
import type {
  Course, CourseAttempt, CourseQuestion, EnrollmentStatus, Poll, PollOutcome, PollResult, PollStatus, SignatureRequest,
  SignatureStatus, Signer,
} from '../types'
/** One place that decides how a follow-up looks and what a person can do with it, so every screen agrees.
 * The rules here mirror the backend (services/polls.py, courses.py, signatures.py), which enforces them. */
export const pollTone: Record<PollStatus, Tone> = { open: 'info', closed: 'success', cancelled: 'neutral' }
export const signatureTone: Record<SignatureStatus, Tone> = { open: 'info', completed: 'success', declined: 'danger', expired: 'warning', cancelled: 'neutral' }
export const enrollmentTone: Record<EnrollmentStatus, Tone> = {
  assigned: 'neutral', in_progress: 'info', awaiting_grade: 'warning', passed: 'success', failed: 'danger', expired: 'warning',
}
export const outcomeTone = (o: PollOutcome): Tone =>
  o === 'winner' || o === 'selected' || o === 'passed' ? 'success' : o === 'rejected' ? 'danger' : 'warning'
// ---------------------------------------------------------------- polls
/** The selection after a person taps an option: one choice replaces the last, several stop at the limit. */
export function toggleChoice(poll: Pick<Poll, 'kind' | 'max_choices'>, selected: string[], id: string): string[] {
  if (poll.kind !== 'multi' || poll.max_choices <= 1) return selected[0] === id && selected.length === 1 ? [] : [id]
  if (selected.includes(id)) return selected.filter((x) => x !== id)
  return selected.length >= poll.max_choices ? selected : [...selected, id]
}
/** Share of the counted ballots an option got, 0 to 100. */
export const share = (r: Pick<PollResult, 'percent'>, id: string): number => r.percent[id] ?? 0
/** Voters who have not voted yet, as a fraction for the progress bar. */
export const turnout = (p: Pick<Poll, 'voted' | 'voters'>): { voted: number; voters: number; pct: number } =>
  ({ voted: p.voted, voters: p.voters, pct: p.voters ? Math.round((p.voted / p.voters) * 100) : 0 })
/** The options a result names, in the order the poll lists them. */
export function chosen(poll: Pick<Poll, 'options'>, r: Pick<PollResult, 'winner' | 'selected'> | null): string[] {
  if (!r) return []
  const ids = r.winner ? [r.winner] : r.selected
  return poll.options.filter((o) => ids.includes(o.id)).map((o) => o.label)
}
// ---------------------------------------------------------------- courses
export function moduleProgress(c: Pick<Course, 'modules'>, done: string[]): { done: number; total: number; pct: number } {
  const total = c.modules.length
  const n = c.modules.filter((m) => done.includes(m.id)).length
  return { done: n, total, pct: total ? Math.round((n / total) * 100) : 0 }
}
/** The answers after a tap: a single or true/false question holds one option, a multi question toggles. */
export function toggleAnswer(q: Pick<CourseQuestion, 'type'>, current: string[], id: string): string[] {
  if (q.type === 'multi') return current.includes(id) ? current.filter((x) => x !== id) : [...current, id]
  return [id]
}
/** How many questions have an answer (a blank free-text answer is not one). */
export function answeredCount(questions: Pick<CourseQuestion, 'id' | 'type'>[], answers: Record<string, string[] | string>): number {
  return questions.filter((q) => {
    const a = answers[q.id]
    return Array.isArray(a) ? a.length > 0 : typeof a === 'string' && a.trim().length > 0
  }).length
}
/** Points typed by a grader, as a number between 0 and the question's points, or null when it is not valid. */
export function parsePoints(raw: string, max: number): number | null {
  if (raw.trim() === '') return null
  const n = Number(raw)
  if (!Number.isFinite(n) || n < 0 || n > max) return null
  return Math.round(n * 100) / 100
}
/** The percent an attempt would get with these grades for its free-text questions (what the server computes on submit). */
export function previewPercent(attempt: Pick<CourseAttempt, 'questions' | 'max_points'>, grades: Record<string, number>): number | null {
  if (!attempt.max_points) return null
  let sum = 0
  for (const q of attempt.questions) {
    const g = grades[q.question_id]
    if (q.points == null && g === undefined) return null // a free-text question with no grade yet
    sum += q.points ?? g
  }
  return Math.round((sum / attempt.max_points) * 1000) / 10
}
/** Where a learner stands in words the UI can translate: which action they have. */
export function nextStep(c: Course): 'read' | 'quiz' | 'wait' | 'done' | 'closed' | 'none' {
  const m = c.mine
  if (!m) return 'none'
  if (m.status === 'passed') return 'done'
  if (m.status === 'failed' || m.status === 'expired' || c.status !== 'published') return 'closed'
  if (m.status === 'awaiting_grade') return 'wait'
  if (m.can_attempt) return 'quiz'
  return 'read'
}
// ---------------------------------------------------------------- signatures
/** The comparison form of a name, as the server compares it (Unicode-normalised, case-folded, single spaces). */
export const normalizeName = (s: string): string => s.normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase()
export const nameMatches = (typed: string, account: string): boolean => normalizeName(typed) !== '' && normalizeName(typed) === normalizeName(account)
/** Whose turn it is in a sequential request: the first signer who has not answered. */
export function nextSigner(r: Pick<SignatureRequest, 'signers' | 'status'>): Signer | null {
  if (r.status !== 'open') return null
  return r.signers.find((s) => s.state === 'pending' || s.state === 'queued') ?? null
}
/** Everything that needs one more thing from this person, for a badge. */
export const waitingTotal = (m: { count: number } | undefined | null): number => m?.count ?? 0
