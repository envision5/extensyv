import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { CourseCard } from './Courses'
import { PollCard } from './Polls'
import { SignatureCard } from './Signatures'
import { ToastProvider } from '../ui'
import type { Course, Poll, SignatureRequest } from '../../types'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const ME = {
  user: { id: 'bob', name: 'Bob Rivera', title: '', email: 'bob@acme.example', status: 'active' }, org: { id: 'acme', name: 'Acme', slug: 'acme' },
  membership: { role: 'member', functional_roles: [] }, orgs: [], csrf_token: 'x', session: { method: 'dev', expires_at: '2030-01-01T00:00:00Z', idle_minutes: 60 },
}
let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn(async (path: string) => (path === '/api/me' ? json(ME) : json({ ok: true })))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())
function show(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider>{ui}</ToastProvider></MemoryRouter></QueryClientProvider>)
}
const calls = (suffix: string) => fetchMock.mock.calls.filter(([p]) => String(p).endsWith(suffix))
const lastBody = (suffix: string) => JSON.parse(String(calls(suffix).at(-1)![1].body))
const poll = (over: Partial<Poll> = {}): Poll => ({
  id: 'p1', extensyv_id: 'm1', flow_step_id: null, title: 'Which day for the review?', detail: '', kind: 'single',
  options: [{ id: 'opt-1', label: 'Tuesday' }, { id: 'opt-2', label: 'Friday' }], max_choices: 1, secret: false, allow_change: true,
  show_progress: false, auto_close: true, rule: 'plurality', threshold: null, quorum: 0, status: 'open', closes_at: null, closed_at: null,
  closed_reason: '', created_by: 'alice', created_by_name: 'Alice Chen', created_at: '2026-01-01T00:00:00Z', content_hash: 'h'.repeat(64),
  eligible: true, voters: 3, voted: 1, voted_ids: ['carol'], have_voted: false, my_vote: null, result: null, votes: null, pending: null, ...over,
})
describe('polls', () => {
  it('lets a voter pick one option and cast it, and abstain when none is picked', async () => {
    show(<PollCard poll={poll()} extensyvId="m1" isOwner={false} />)
    expect(screen.getByTestId('vote-send')).toHaveTextContent('Abstain')
    await userEvent.click(screen.getByTestId('vote-opt-2'))
    expect(screen.getByTestId('vote-opt-2')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('vote-opt-1'))
    expect(screen.getByTestId('vote-opt-2')).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByTestId('vote-send')).toHaveTextContent('Cast my vote')
    await userEvent.click(screen.getByTestId('vote-send'))
    await waitFor(() => expect(calls('/polls/p1/vote')).toHaveLength(1))
    expect(lastBody('/polls/p1/vote')).toEqual({ options: ['opt-1'] })
  })
  it('says who voted for what only for an open ballot, and never offers a vote to someone who was not asked', () => {
    const open = poll({ status: 'closed', closed_reason: 'all_voted', votes: [{ user_id: 'carol', name: 'Carol Okafor', options: ['opt-2'] }],
      result: { rule: 'plurality', kind: 'single', counts: { 'opt-1': 0, 'opt-2': 1 }, percent: { 'opt-1': 0, 'opt-2': 100 }, base: 1, turnout: 1, eligible: 3,
        abstained: 0, turnout_percent: 33.3, quorum: 0, quorum_met: true, winner: 'opt-2', selected: [], leaders: ['opt-2'], outcome: 'winner' } })
    show(<PollCard poll={open} extensyvId="m1" isOwner={false} />)
    expect(screen.getByTestId('poll-result')).toHaveTextContent('Friday won')
    expect(screen.getByTestId('poll-votes')).toHaveTextContent('Carol Okafor')
    expect(screen.queryByTestId('vote-form')).not.toBeInTheDocument()
  })
  it('reports a tie as a tie, not as a winner', () => {
    const tied = poll({ status: 'closed', closed_reason: 'owner', result: { rule: 'plurality', kind: 'single', counts: { 'opt-1': 1, 'opt-2': 1 },
      percent: { 'opt-1': 50, 'opt-2': 50 }, base: 2, turnout: 2, eligible: 3, abstained: 0, turnout_percent: 66.7, quorum: 0, quorum_met: true,
      winner: null, selected: [], leaders: ['opt-1', 'opt-2'], outcome: 'tie' } })
    show(<PollCard poll={tied} extensyvId="m1" isOwner />)
    expect(screen.getByTestId('poll-result')).toHaveTextContent(/Tied/)
    expect(screen.getByTestId('poll-result')).not.toHaveTextContent('won')
  })
  it('shows a secret ballot as secret and the owner who has not voted yet', () => {
    show(<PollCard poll={poll({ secret: true, pending: [{ user_id: 'bob', name: 'Bob Rivera' }] })} extensyvId="m1" isOwner />)
    expect(screen.getAllByText('Secret ballot').length).toBeGreaterThan(0)
    expect(screen.getByTestId('poll-pending')).toHaveTextContent('Bob Rivera')
    expect(screen.getByText('Nobody sees how you voted, not even in the result.')).toBeInTheDocument()
  })
})
const sig = (over: Partial<SignatureRequest> = {}): SignatureRequest => ({
  id: 's1', extensyv_id: 'm1', flow_step_id: null, title: 'Vendor policy', body: 'We adopt the policy.', body_hash: 'a'.repeat(64), source: 'text',
  ordered: false, status: 'open', due_at: null, created_by: 'alice', created_by_name: 'Alice Chen', created_at: '2026-01-01T00:00:00Z', closed_at: null,
  closed_reason: '', evidence_hash: null, is_signer: true, can_sign: true, my_state: 'pending', signed: 0,
  signers: [{ user_id: 'bob', name: 'Bob Rivera', role: 'Procurement', state: 'pending', at: null, typed_name: null, seal: null, reason: null }], ...over,
})
describe('signatures', () => {
  it('opens the sign button only when the typed name is the account name and the person says they mean it', async () => {
    show(<SignatureCard r={sig()} extensyvId="m1" isOwner={false} />)
    await screen.findByText(/as it appears on your account: Bob Rivera/)  // the signed-in person has loaded
    const send = screen.getByTestId('sign-send')
    expect(send).toBeDisabled()
    await userEvent.type(screen.getByTestId('sign-name'), 'Robert Rivera')
    await userEvent.click(screen.getByTestId('sign-intent'))
    expect(send).toBeDisabled()
    await userEvent.clear(screen.getByTestId('sign-name'))
    await userEvent.type(screen.getByTestId('sign-name'), 'bob   rivera')
    expect(send).toBeEnabled()
    await userEvent.click(send)
    await waitFor(() => expect(calls('/signatures/s1/sign')).toHaveLength(1))
    expect(lastBody('/signatures/s1/sign')).toEqual({ typed_name: 'bob   rivera', body_hash: 'a'.repeat(64), intent: true })
  })
  it('shows the document, who signed and no form to someone who cannot sign', () => {
    show(<SignatureCard r={sig({ can_sign: false, my_state: 'signed', signed: 1, status: 'completed', evidence_hash: 'e'.repeat(64),
      signers: [{ user_id: 'bob', name: 'Bob Rivera', role: '', state: 'signed', at: '2026-01-02T00:00:00Z', typed_name: 'Bob Rivera', seal: 'abc123', reason: null }] })}
      extensyvId="m1" isOwner />)
    expect(screen.queryByTestId('sign-form')).not.toBeInTheDocument()
    expect(screen.getByTestId('signature-body')).toHaveTextContent('We adopt the policy.')
    expect(within(screen.getByTestId('signer')).getByText('Signed')).toBeInTheDocument()
    expect(screen.getByTestId('verify-signatures')).toBeInTheDocument()
  })
})
const course = (over: Partial<Course> = {}): Course => ({
  id: 'c1', extensyv_id: 'm1', flow_step_id: null, title: 'Vendor security', summary: '', status: 'published', pass_percent: 70, max_attempts: 2,
  require_modules: true, reveal: 'after_pass', due_at: null, published_at: null, closed_at: null, content_hash: 'c'.repeat(64), created_by: 'alice',
  created_by_name: 'Alice Chen', learners: ['bob'], graders: [], has_quiz: true, max_points: 2, is_grader: false, is_owner: false, is_learner: true,
  modules: [{ id: 'm1', title: 'Passwords', body: 'Use a manager.', minutes: 5 }], question_count: 2, suggested_questions: null, roster: null, stats: null,
  questions: [
    { id: 'q1', type: 'single', prompt: 'What stores passwords?', options: [{ id: 'a', label: 'A manager' }, { id: 'b', label: 'A notebook' }], points: 1, partial: false },
    { id: 'q2', type: 'short', prompt: 'Explain phishing.', options: [], points: 1, partial: true },
  ],
  mine: { id: 'e1', user_id: 'bob', name: 'Bob Rivera', status: 'in_progress', modules_done: ['m1'], attempts_used: 0, best_percent: null, started_at: null,
    finished_at: null, certificate: null, can_attempt: true },
  attempts: [], ...over,
})
describe('courses', () => {
  it('gives a learner the lessons and the quiz, with no answer key, and submits what they chose', async () => {
    show(<CourseCard course={course()} extensyvId="m1" />)
    expect(screen.getByTestId('module-m1')).toHaveTextContent('Passwords')
    expect(screen.getByTestId('quiz-submit')).toBeDisabled()
    await userEvent.click(screen.getByTestId('choice-q1-a'))
    await userEvent.type(screen.getByTestId('answer-q2'), 'A deceptive email.')
    expect(screen.getByText('2 of 2 answered')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('quiz-submit'))
    await waitFor(() => expect(calls('/courses/c1/attempts')).toHaveLength(1))
    expect(lastBody('/courses/c1/attempts')).toEqual({ answers: { q1: ['a'], q2: 'A deceptive email.' } })
  })
  it('keeps the quiz closed until the modules are read', () => {
    show(<CourseCard course={course({ mine: { ...course().mine!, modules_done: [], can_attempt: false } })} extensyvId="m1" />)
    expect(screen.queryByTestId('quiz-form')).not.toBeInTheDocument()
    expect(screen.getByText('Mark every module as read to open the quiz.')).toBeInTheDocument()
  })
  it('lets a grader see the written answer, use a suggestion, and save only valid points', async () => {
    const pending = {
      id: 'a1', course_id: 'c1', user_id: 'bob', name: 'Bob Rivera', number: 1, status: 'needs_grading' as const, points: null, max_points: 2, percent: null,
      passed: null, graded_by: null, graded_at: null, submitted_at: '2026-01-02T00:00:00Z',
      questions: [{ question_id: 'q1', answer: ['a'], max: 1, points: 1 }, { question_id: 'q2', answer: 'A deceptive email.', max: 1, points: null,
        suggestion: { points: 1, reason: 'Uses the key terms.' } }],
    }
    show(<CourseCard course={course({ mine: null, is_learner: false, is_grader: true, is_owner: true, pending_grading: [pending], roster: [], attempts: [] })} extensyvId="m1" />)
    expect(screen.getByTestId('learner-answer')).toHaveTextContent('A deceptive email.')
    expect(screen.getByTestId('save-grades')).toBeDisabled()
    await userEvent.type(screen.getByTestId('points-q2'), '5')
    expect(screen.getByTestId('save-grades')).toBeDisabled() // above the question's points
    await userEvent.clear(screen.getByTestId('points-q2'))
    await userEvent.click(within(screen.getByTestId('suggestion')).getByRole('button', { name: 'Use it' }))
    expect(screen.getByTestId('points-q2')).toHaveValue(1)
    expect(screen.getByTestId('grade-preview')).toHaveTextContent('100%')
    await userEvent.click(screen.getByTestId('save-grades'))
    await waitFor(() => expect(calls('/attempts/a1/grade')).toHaveLength(1))
    expect(lastBody('/attempts/a1/grade')).toEqual({ grades: [{ question_id: 'q2', points: 1 }] })
  })
})
