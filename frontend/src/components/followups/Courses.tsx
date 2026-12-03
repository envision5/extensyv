import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Award, BookOpen, Check, GraduationCap, Hourglass, Sparkles } from 'lucide-react'
import { api } from '../../api/client'
import { answeredCount, enrollmentTone, moduleProgress, nextStep, parsePoints, previewPercent, toggleAnswer } from '../../lib/followups'
import { fullDate, num } from '../../lib/format'
import type { AttemptQuestion, Course, CourseAttempt, CourseQuestion } from '../../types'
import { Badge, Button, Dialog, ErrorNote, Input, Notice, Progress, RelTime, Textarea, cn, useToast } from '../ui'
import { CourseDraftEditor } from './CourseAuthoring'
import { useRefreshFollowups } from './shared'
const courseTone = { draft: 'neutral', published: 'info', closed: 'success', cancelled: 'neutral' } as const
const KEYED = (q: CourseQuestion) => q.correct !== undefined
/** The options of a choice question as tap targets; once a key is shown, the right ones are marked. */
function Choices({ q, value, onChange, disabled }: { q: CourseQuestion; value: string[]; onChange?: (v: string[]) => void; disabled?: boolean }) {
  const { t } = useTranslation()
  const multi = q.type === 'multi'
  return (
    <div role={multi ? 'group' : 'radiogroup'} aria-label={q.prompt} className="mt-2 flex flex-wrap gap-2">
      {q.options.map((o) => {
        const on = value.includes(o.id)
        const right = KEYED(q) && q.correct!.includes(o.id)
        return (
          <button key={o.id} type="button" role={multi ? 'checkbox' : 'radio'} aria-checked={on} disabled={disabled || !onChange}
            data-testid={`choice-${q.id}-${o.id}`} onClick={() => onChange?.(toggleAnswer(q, value, o.id))}
            className={cn('inline-flex min-h-8 items-center gap-1.5 rounded-md border px-3 py-1 text-left text-base pointer-coarse:min-h-11',
              on ? 'border-fg bg-selected font-medium text-fg shadow-panel' : 'border-border-strong bg-panel text-muted',
              onChange && !disabled && 'hover:text-fg', right && 'border-success')}>
            {right && <Check aria-hidden className="h-3.5 w-3.5 text-success" strokeWidth={2} />}
            <span>{o.label}</span>
            {right && <span className="sr-only">{t('followups.course.rightAnswer')}</span>}
          </button>
        )
      })}
    </div>
  )
}
function Modules({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const refresh = useRefreshFollowups()
  const done = course.mine?.modules_done ?? []
  const mark = useMutation({ mutationFn: (v: { id: string; done: boolean }) => api.moduleDone(extensyvId, course.id, v.id, v.done), onSettled: refresh })
  const open = course.status === 'published' && !!course.mine && !['passed', 'failed', 'expired'].includes(course.mine.status)
  const p = moduleProgress(course, done)
  return (
    <div className="space-y-2" data-testid="course-modules">
      <div className="flex items-center gap-3 text-sm text-muted"><span className="tabular-nums">{t('followups.course.modulesDone', { done: p.done, total: p.total })}</span><Progress value={p.done} total={Math.max(1, p.total)} className="max-w-48" /></div>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {course.modules.map((m) => (
          <li key={m.id} data-testid={`module-${m.id}`}>
            <details className="group">
              <summary className="flex cursor-pointer items-center gap-2 px-3 py-2 text-base text-fg">
                <BookOpen aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1 font-medium">{m.title}</span>
                <span className="text-xs text-muted">{t('common.minutes', { count: m.minutes })}</span>
                {done.includes(m.id) && <Badge tone="success" icon={Check}>{t('followups.course.read')}</Badge>}
              </summary>
              <div className="border-t border-border px-3 py-3">
                <p className="max-w-[72ch] whitespace-pre-wrap text-base text-fg">{m.body}</p>
                {open && (
                  <Button size="sm" className="mt-3" variant={done.includes(m.id) ? 'ghost' : 'secondary'} loading={mark.isPending && mark.variables?.id === m.id}
                    onClick={() => mark.mutate({ id: m.id, done: !done.includes(m.id) })} data-testid={`mark-${m.id}`}>
                    {done.includes(m.id) ? t('followups.course.unmark') : t('followups.course.markRead')}
                  </Button>
                )}
              </div>
            </details>
          </li>
        ))}
      </ul>
      <ErrorNote error={mark.error} />
    </div>
  )
}
function QuizForm({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [answers, setAnswers] = useState<Record<string, string[] | string>>({})
  const submit = useMutation({
    mutationFn: () => api.submitAttempt(extensyvId, course.id, answers),
    onSuccess: () => { setAnswers({}); toast(t('followups.course.submitted'), 'success') },
    onSettled: refresh,
  })
  const left = course.mine ? Math.max(0, course.max_attempts - course.mine.attempts_used) : 0
  const count = answeredCount(course.questions, answers)
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit.mutate() }} data-testid="quiz-form">
      <p className="text-sm text-muted">{course.max_attempts ? t('followups.course.attemptsLeft', { count: left }) : t('followups.course.unlimited')} · {t('followups.course.passMark', { percent: course.pass_percent })}</p>
      <ol className="space-y-4">
        {course.questions.map((q, i) => (
          <li key={q.id} className="rounded-lg border border-border px-3 py-3" data-testid={`question-${q.id}`}>
            <p className="text-base font-medium text-fg"><span className="mr-1.5 text-muted tabular-nums">{i + 1}.</span>{q.prompt} <span className="text-xs font-normal text-muted">({t('followups.course.points', { count: q.points })})</span></p>
            {q.type === 'short'
              ? <Textarea rows={3} className="mt-2" aria-label={q.prompt} maxLength={8000} value={(answers[q.id] as string) ?? ''} onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} data-testid={`answer-${q.id}`} />
              : <>
                  {q.type === 'multi' && <p className="mt-0.5 text-xs text-muted">{t('followups.course.pickAll')}</p>}
                  <Choices q={q} value={(answers[q.id] as string[]) ?? []} onChange={(v) => setAnswers({ ...answers, [q.id]: v })} />
                </>}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" loading={submit.isPending} disabled={count === 0} data-testid="quiz-submit">{t('followups.course.submit')}</Button>
        <span className="text-sm text-muted tabular-nums">{t('followups.course.answered', { count, total: course.questions.length })}</span>
      </div>
      <ErrorNote error={submit.error} />
    </form>
  )
}
function AttemptRow({ a, course }: { a: CourseAttempt; course: Course }) {
  const { t } = useTranslation()
  const byId = new Map(course.questions.map((q) => [q.id, q]))
  return (
    <li className="px-3 py-2.5 text-sm" data-testid="attempt">
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-fg">{t('followups.course.attemptN', { n: a.number })}</span>
        {a.status === 'needs_grading' ? <Badge tone="warning" icon={Hourglass}>{t('followups.course.waitingGrade')}</Badge>
          : <Badge tone={a.passed ? 'success' : 'danger'}>{a.passed ? t('followups.course.passed') : t('followups.course.notPassed')} · {num(a.percent ?? 0, { maximumFractionDigits: 1 })}%</Badge>}
        <span className="text-muted">{fullDate(a.submitted_at)}</span>
      </p>
      {a.status === 'graded' && (
        <ul className="mt-1.5 space-y-0.5">
          {a.questions.map((q) => {
            const spec = byId.get(q.question_id)
            return (
              <li key={q.question_id} className="text-muted">
                <span className="text-fg">{spec?.prompt ?? q.question_id}</span> · {num(q.points ?? 0, { maximumFractionDigits: 2 })}/{num(q.max, { maximumFractionDigits: 2 })}
                {q.correct === false && <span className="text-danger"> · {t('followups.course.wrong')}</span>}
                {q.feedback && <span className="block text-fg">{q.feedback}</span>}
                {spec && KEYED(spec) && spec.explanation && <span className="block">{spec.explanation}</span>}
              </li>
            )
          })}
        </ul>
      )}
    </li>
  )
}
function CertificateButton({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const cert = useQuery({ queryKey: ['certificate', course.id], queryFn: () => api.certificate(extensyvId, course.id), enabled: open })
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)} data-testid="certificate-open"><Award aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('followups.course.certificate')}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('followups.course.certificate')} description={t('followups.course.certificateHint')}
        footer={<><Button variant="ghost" onClick={() => setOpen(false)}>{t('common.close')}</Button><Button variant="primary" onClick={() => window.print()}>{t('followups.course.print')}</Button></>}>
        {cert.data && (
          <div className="space-y-1 rounded-lg border border-border-strong p-4 text-center" data-testid="certificate">
            <GraduationCap aria-hidden className="mx-auto h-8 w-8 text-muted" strokeWidth={1.25} />
            <p className="text-sm text-muted">{t('followups.course.certifies')}</p>
            <p className="text-xl font-semibold text-fg">{cert.data.learner}</p>
            <p className="text-sm text-muted">{t('followups.course.completed')}</p>
            <p className="text-lg text-fg">{cert.data.title}</p>
            <p className="text-sm text-muted tabular-nums">{num(cert.data.percent, { maximumFractionDigits: 1 })}% · {fullDate(cert.data.issued_at)}</p>
            <p className="break-all pt-2 font-mono text-xs text-faint" title={cert.data.hash}>{cert.data.hash}</p>
            <Badge tone={cert.data.valid ? 'success' : 'danger'}>{cert.data.valid ? t('followups.course.certValid') : t('followups.course.certInvalid')}</Badge>
          </div>
        )}
        <ErrorNote error={cert.error} />
      </Dialog>
    </>
  )
}
/** A learner's view: read the modules, take the quiz, see what happened. */
function LearnerPanel({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const step = nextStep(course)
  const mine = course.mine!
  return (
    <div className="space-y-4" data-testid="learner-panel">
      <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone={enrollmentTone[mine.status]}>{t(`followups.course.enrollment.${mine.status}`)}</Badge>
        {mine.best_percent != null && <span className="tabular-nums">{t('followups.course.best', { percent: num(mine.best_percent, { maximumFractionDigits: 1 }) })}</span>}
        {mine.status === 'passed' && <CertificateButton course={course} extensyvId={extensyvId} />}
      </p>
      <Modules course={course} extensyvId={extensyvId} />
      {course.has_quiz && step === 'read' && course.require_modules && <p className="text-sm text-muted">{t('followups.course.readFirst')}</p>}
      {course.has_quiz && step === 'wait' && <Notice tone="warning" icon>{t('followups.course.waitingGradeBody')}</Notice>}
      {step === 'quiz' && <QuizForm course={course} extensyvId={extensyvId} />}
      {!course.has_quiz && mine.status === 'passed' && <Notice tone="success">{t('followups.course.readingDone')}</Notice>}
      {course.attempts.length > 0 && (
        <div><h4 className="mb-1.5 text-sm font-semibold text-fg">{t('followups.course.attempts')}</h4>
          <ul className="divide-y divide-border rounded-lg border border-border">{course.attempts.map((a) => <AttemptRow key={a.id} a={a} course={course} />)}</ul></div>
      )}
    </div>
  )
}
function AnswerBlock({ q, spec }: { q: AttemptQuestion; spec: CourseQuestion | undefined }) {
  const { t } = useTranslation()
  return (
    <div className="rounded-md border border-border bg-subtle/40 px-3 py-2 text-sm">
      <p className="font-medium text-fg">{spec?.prompt}</p>
      <p className="mt-1 whitespace-pre-wrap text-fg" data-testid="learner-answer">{typeof q.answer === 'string' && q.answer ? q.answer : <span className="text-muted">{t('followups.course.noAnswer')}</span>}</p>
      {spec?.model_answer && <p className="mt-1 text-muted"><span className="font-medium">{t('followups.course.modelAnswer')}:</span> {spec.model_answer}</p>}
      {spec?.rubric && <p className="text-muted"><span className="font-medium">{t('followups.course.rubric')}:</span> {spec.rubric}</p>}
    </div>
  )
}
/** A grader's view of one attempt: the free-text answers, a suggestion if they ask for one, points and feedback. */
function GradeAttempt({ a, course, extensyvId }: { a: CourseAttempt; course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const shorts = a.questions.filter((q) => q.points == null)
  const [points, setPoints] = useState<Record<string, string>>({})
  const [feedback, setFeedback] = useState<Record<string, string>>({})
  const byId = new Map(course.questions.map((q) => [q.id, q]))
  const parsed = Object.fromEntries(shorts.map((q) => [q.question_id, parsePoints(points[q.question_id] ?? '', q.max)]))
  const ready = shorts.every((q) => parsed[q.question_id] !== null)
  const preview = ready ? previewPercent(a, parsed as Record<string, number>) : null
  const suggest = useMutation({ mutationFn: () => api.suggestGrades(extensyvId, course.id, a.id), onSettled: refresh })
  const save = useMutation({
    mutationFn: () => api.gradeAttempt(extensyvId, course.id, a.id, shorts.map((q) => ({ question_id: q.question_id, points: parsed[q.question_id]!, feedback: feedback[q.question_id]?.trim() || undefined }))),
    onSuccess: () => toast(t('followups.course.graded'), 'success'),
    onSettled: refresh,
  })
  return (
    <li className="space-y-3 px-3 py-3" data-testid="grade-attempt">
      <p className="flex flex-wrap items-center gap-2 text-sm"><span className="font-medium text-fg">{a.name}</span><span className="text-muted">{t('followups.course.attemptN', { n: a.number })} · <RelTime iso={a.submitted_at} /></span></p>
      {shorts.map((q) => (
        <div key={q.question_id} className="space-y-2">
          <AnswerBlock q={q} spec={byId.get(q.question_id)} />
          {q.suggestion && (
            <p className="flex flex-wrap items-center gap-2 text-sm text-muted" data-testid="suggestion">
              <Sparkles aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{t('followups.course.suggested', { points: q.suggestion.points, max: q.max })} · {q.suggestion.reason}
              <Button size="sm" variant="ghost" onClick={() => setPoints({ ...points, [q.question_id]: String(q.suggestion!.points) })}>{t('followups.course.useSuggestion')}</Button>
            </p>
          )}
          <div className="grid gap-2 sm:grid-cols-[8rem_minmax(0,1fr)]">
            <label className="text-sm text-muted">{t('followups.course.pointsOf', { max: q.max })}
              <Input type="number" min={0} max={q.max} step="0.5" value={points[q.question_id] ?? ''} onChange={(e) => setPoints({ ...points, [q.question_id]: e.target.value })}
                aria-invalid={points[q.question_id] !== undefined && points[q.question_id] !== '' && parsed[q.question_id] === null} className="tabular-nums" data-testid={`points-${q.question_id}`} />
            </label>
            <label className="text-sm text-muted">{t('followups.course.feedback')}
              <Input value={feedback[q.question_id] ?? ''} maxLength={2000} onChange={(e) => setFeedback({ ...feedback, [q.question_id]: e.target.value })} />
            </label>
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" loading={suggest.isPending} onClick={() => suggest.mutate()} data-testid="ask-suggestion"><Sparkles aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('followups.course.askSuggestion')}</Button>
        <Button size="sm" variant="primary" disabled={!ready} loading={save.isPending} onClick={() => save.mutate()} data-testid="save-grades">{t('followups.course.saveGrades')}</Button>
        {preview !== null && <span className="text-sm text-muted tabular-nums" data-testid="grade-preview">{t('followups.course.preview', { percent: num(preview, { maximumFractionDigits: 1 }), pass: course.pass_percent })}</span>}
      </div>
      <p className="text-xs text-muted">{t('followups.course.suggestionNote')}</p>
      <ErrorNote error={suggest.error ?? save.error} />
    </li>
  )
}
function Roster({ course }: { course: Course }) {
  const { t } = useTranslation()
  if (!course.roster?.length) return null
  const s = course.stats
  return (
    <div className="space-y-2" data-testid="roster">
      {s && <p className="text-sm text-muted tabular-nums">{t('followups.course.stats', { passed: s.passed, learners: s.learners, awaiting: s.awaiting_grade })}{s.average_percent != null && ` · ${t('followups.course.average', { percent: num(s.average_percent, { maximumFractionDigits: 1 }) })}`}</p>}
      <ul className="divide-y divide-border rounded-lg border border-border">
        {course.roster.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm" data-testid="roster-row">
            <span className="min-w-0 flex-1 truncate text-fg">{r.name}</span>
            <span className="text-muted tabular-nums">{t('followups.course.modulesDone', { done: r.modules_done.length, total: course.modules.length })}</span>
            {r.best_percent != null && <span className="text-muted tabular-nums">{num(r.best_percent, { maximumFractionDigits: 1 })}%</span>}
            <Badge tone={enrollmentTone[r.status]}>{t(`followups.course.enrollment.${r.status}`)}</Badge>
          </li>
        ))}
      </ul>
    </div>
  )
}
/** One course: for a learner, the lessons and quiz; for the owner, drafting, publishing, the roster and grading. */
export function CourseCard({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const close = useMutation({ mutationFn: () => api.closeCourse(extensyvId, course.id), onSuccess: () => toast(t('followups.course.closedToast'), 'success'), onSettled: refresh })
  const cancel = useMutation({ mutationFn: () => api.cancelCourse(extensyvId, course.id), onSettled: refresh })
  const waiting = course.pending_grading ?? []
  return (
    <article className="px-4 py-4" data-testid="course" data-status={course.status} aria-label={course.title}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex flex-wrap items-center gap-2 text-md font-medium text-fg"><GraduationCap aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{course.title}</h3>
          {course.summary && <p className="mt-1 max-w-[72ch] whitespace-pre-wrap text-base text-muted">{course.summary}</p>}
        </div>
        <Badge tone={courseTone[course.status]}>{t(`followups.course.status.${course.status}`)}</Badge>
      </div>
      <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-sm text-muted">
        <span>{t('followups.course.modulesN', { count: course.modules.length })}</span>
        {course.has_quiz && <span>{t('followups.course.questionsN', { count: course.question_count })}</span>}
        {course.has_quiz && <span>{t('followups.course.passMark', { percent: course.pass_percent })}</span>}
        {course.due_at && course.status === 'published' && <span>{t('followups.course.due')} <RelTime iso={course.due_at} /></span>}
        <span>{t('followups.course.learnersN', { count: course.learners.length })}</span>
      </p>
      <div className="mt-4 space-y-5">
        {course.mine && <LearnerPanel course={course} extensyvId={extensyvId} />}
        {course.is_owner && course.status === 'draft' && <CourseDraftEditor course={course} extensyvId={extensyvId} />}
        {course.is_grader && course.status !== 'draft' && <Roster course={course} />}
        {waiting.length > 0 && (
          <div><h4 className="mb-1.5 text-sm font-semibold text-fg">{t('followups.course.toGrade', { count: waiting.length })}</h4>
            <ul className="divide-y divide-border rounded-lg border border-border">{waiting.map((a) => <GradeAttempt key={a.id} a={a} course={course} extensyvId={extensyvId} />)}</ul></div>
        )}
        {!course.mine && !course.is_grader && <p className="text-sm text-muted">{t('followups.course.notAsked')}</p>}
      </div>
      {course.is_owner && ['draft', 'published'].includes(course.status) && (
        <div className="mt-4 flex flex-wrap gap-2">
          {course.status === 'published' && <Button size="sm" loading={close.isPending} onClick={() => close.mutate()} data-testid="course-close">{t('followups.course.close')}</Button>}
          <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()} data-testid="course-cancel">{t('followups.course.cancel')}</Button>
        </div>
      )}
      <ErrorNote error={close.error ?? cancel.error} />
    </article>
  )
}
