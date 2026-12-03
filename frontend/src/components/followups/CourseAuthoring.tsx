import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Sparkles, Trash2, X } from 'lucide-react'
import { api } from '../../api/client'
import type { Course, CourseInput, CourseQuestion, QuestionInput, QuestionType, RevealMode } from '../../types'
import { Badge, Button, Checkbox, Dialog, ErrorNote, Field, IconButton, Input, Notice, Select, Switch, Textarea, useToast } from '../ui'
import { useRefreshFollowups } from './shared'
const TYPES: QuestionType[] = ['single', 'multi', 'true_false', 'short']
const REVEALS: RevealMode[] = ['after_pass', 'after_submit', 'after_close', 'never']
/** The question as the course stores it, turned back into what the API accepts. */
const toInput = (q: CourseQuestion): QuestionInput => ({
  id: q.id, type: q.type, prompt: q.prompt, points: q.points, partial: q.partial, explanation: q.explanation ?? '',
  options: q.type === 'single' || q.type === 'multi' ? q.options.map((o) => ({ label: o.label, correct: !!q.correct?.includes(o.id) })) : undefined,
  answer: q.type === 'true_false' ? q.correct?.[0] === 'true' : undefined, rubric: q.rubric ?? '', model_answer: q.model_answer ?? '',
})
interface OptionRow { label: string; correct: boolean }
/** One question: its type, the prompt, the options with the right ones ticked, or a true/false answer, or a rubric. */
export function QuestionDialog({ open, onClose, onSave }: { open: boolean; onClose: () => void; onSave: (q: QuestionInput) => void }) {
  const { t } = useTranslation()
  const [type, setType] = useState<QuestionType>('single')
  const [prompt, setPrompt] = useState('')
  const [points, setPoints] = useState('1')
  const [options, setOptions] = useState<OptionRow[]>([{ label: '', correct: true }, { label: '', correct: false }])
  const [answer, setAnswer] = useState(true)
  const [partial, setPartial] = useState(false)
  const [rubric, setRubric] = useState('')
  const [model, setModel] = useState('')
  const [why, setWhy] = useState('')
  const filled = options.filter((o) => o.label.trim())
  const right = filled.filter((o) => o.correct).length
  const choiceOk = filled.length >= 2 && (type === 'multi' ? right >= 1 : right === 1)
  const ready = prompt.trim() && Number(points) > 0 && (type === 'single' || type === 'multi' ? choiceOk : true)
  const setRow = (i: number, patch: Partial<OptionRow>) => setOptions(options.map((o, j) => (j === i ? { ...o, ...patch } : o)))
  const save = () => {
    const base = { type, prompt: prompt.trim(), points: Number(points), explanation: why.trim() }
    onSave(type === 'short' ? { ...base, rubric: rubric.trim(), model_answer: model.trim() }
      : type === 'true_false' ? { ...base, answer }
        : { ...base, partial: type === 'multi' && partial, options: filled.map((o) => ({ label: o.label.trim(), correct: o.correct })) })
    onClose()
  }
  return (
    <Dialog open={open} onClose={onClose} title={t('followups.course.newQuestion')} description={t('followups.course.keyNote')}
      footer={<><Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button><Button variant="primary" disabled={!ready} onClick={save} data-testid="question-save">{t('common.add')}</Button></>}>
      <div className="space-y-4" data-testid="question-form">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_7rem]">
          <Field label={t('followups.course.questionType')}>
            <Select value={type} onChange={(e) => { setType(e.target.value as QuestionType); setOptions(options.map((o, i) => ({ ...o, correct: i === 0 }))) }} data-testid="question-type">
              {TYPES.map((x) => <option key={x} value={x}>{t(`followups.course.type.${x}`)}</option>)}
            </Select>
          </Field>
          <Field label={t('followups.course.pointsLabel')}><Input type="number" min={0.5} step={0.5} value={points} onChange={(e) => setPoints(e.target.value)} className="tabular-nums" /></Field>
        </div>
        <Field label={t('followups.course.prompt')}><Textarea rows={2} value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={2000} data-testid="question-prompt" /></Field>
        {(type === 'single' || type === 'multi') && (
          <fieldset>
            <legend className="mb-1 text-sm font-medium text-fg">{t('followups.course.options')}</legend>
            <p className="mb-2 text-sm text-muted">{type === 'single' ? t('followups.course.tickOne') : t('followups.course.tickAll')}</p>
            <div className="space-y-2">
              {options.map((o, i) => (
                <div key={i} className="flex items-center gap-2">
                  <input type={type === 'single' ? 'radio' : 'checkbox'} name="right" checked={o.correct} aria-label={t('followups.course.isRight', { n: i + 1 })}
                    onChange={(e) => (type === 'single' ? setOptions(options.map((x, j) => ({ ...x, correct: j === i }))) : setRow(i, { correct: e.target.checked }))} className="h-4 w-4 accent-accent" />
                  <Input value={o.label} onChange={(e) => setRow(i, { label: e.target.value })} aria-label={t('followups.course.optionN', { n: i + 1 })} maxLength={300} data-testid={`option-${i}`} />
                  <IconButton aria-label={t('common.remove')} disabled={options.length <= 2} onClick={() => setOptions(options.filter((_, j) => j !== i))}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
                </div>
              ))}
            </div>
            <Button size="sm" variant="ghost" className="mt-2" disabled={options.length >= 10} onClick={() => setOptions([...options, { label: '', correct: false }])}><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('followups.course.addOption')}</Button>
            {type === 'multi' && <Switch checked={partial} onCheckedChange={setPartial} label={t('followups.course.partial')} description={t('followups.course.partialHint')} />}
          </fieldset>
        )}
        {type === 'true_false' && (
          <div role="radiogroup" aria-label={t('followups.course.statementIs')} className="flex gap-2">
            {[true, false].map((v) => (
              <button key={String(v)} type="button" role="radio" aria-checked={answer === v} onClick={() => setAnswer(v)}
                className={`h-8 rounded-md border px-3 text-base ${answer === v ? 'border-fg bg-selected font-medium text-fg' : 'border-border-strong text-muted'}`}>{v ? t('followups.course.true') : t('followups.course.false')}</button>
            ))}
          </div>
        )}
        {type === 'short' && (
          <>
            <Field label={t('followups.course.modelAnswer')} hint={t('followups.course.modelAnswerHint')} optional><Textarea rows={2} value={model} onChange={(e) => setModel(e.target.value)} maxLength={4000} /></Field>
            <Field label={t('followups.course.rubric')} hint={t('followups.course.rubricHint')} optional><Textarea rows={2} value={rubric} onChange={(e) => setRubric(e.target.value)} maxLength={2000} /></Field>
          </>
        )}
        <Field label={t('followups.course.explanation')} hint={t('followups.course.explanationHint')} optional><Input value={why} onChange={(e) => setWhy(e.target.value)} maxLength={2000} /></Field>
      </div>
    </Dialog>
  )
}
function QuestionLine({ q, onRemove }: { q: CourseQuestion; onRemove?: () => void }) {
  const { t } = useTranslation()
  return (
    <li className="flex items-start gap-2 px-3 py-2 text-sm" data-testid="draft-question">
      <span className="min-w-0 flex-1">
        <span className="text-fg">{q.prompt}</span>
        <span className="mt-0.5 block text-muted">
          {t(`followups.course.type.${q.type}`)} · {t('followups.course.points', { count: q.points })}
          {q.options.length > 0 && q.type !== 'true_false' && ` · ${q.options.map((o) => (q.correct?.includes(o.id) ? `✓ ${o.label}` : o.label)).join(' / ')}`}
          {q.type === 'true_false' && ` · ${q.correct?.[0] === 'true' ? t('followups.course.true') : t('followups.course.false')}`}
        </span>
      </span>
      {onRemove && <IconButton aria-label={t('common.remove')} onClick={onRemove}><Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>}
    </li>
  )
}
/** A draft course: the quiz the owner is writing, the questions an agent drafted for them to accept, and publishing. */
export function CourseDraftEditor({ course, extensyvId }: { course: Course; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [adding, setAdding] = useState(false)
  const questions = course.draft_questions ?? course.questions
  const suggested = course.suggested_questions ?? []
  const save = useMutation({ mutationFn: (qs: QuestionInput[]) => api.setQuestions(extensyvId, course.id, qs), onSettled: refresh })
  const suggest = useMutation({ mutationFn: () => api.suggestQuestions(extensyvId, course.id, 5), onSettled: refresh })
  const accept = useMutation({ mutationFn: (ids: string[]) => api.acceptQuestions(extensyvId, course.id, ids), onSettled: refresh })
  const discard = useMutation({ mutationFn: (ids: string[]) => api.discardQuestions(extensyvId, course.id, ids), onSettled: refresh })
  const publish = useMutation({ mutationFn: () => api.publishCourse(extensyvId, course.id), onSuccess: () => toast(t('followups.course.published'), 'success'), onSettled: refresh })
  return (
    <div className="space-y-4 rounded-lg border border-dashed border-border-strong p-3" data-testid="course-draft">
      <Notice tone="info">{t('followups.course.draftNote')}</Notice>
      <div>
        <h4 className="mb-1.5 flex items-center gap-2 text-sm font-semibold text-fg">{t('followups.course.quiz')}<span className="text-xs font-normal text-muted tabular-nums">{questions.length}</span></h4>
        {questions.length > 0
          ? <ul className="divide-y divide-border rounded-lg border border-border">{questions.map((q) => <QuestionLine key={q.id} q={q} onRemove={() => save.mutate(questions.filter((x) => x.id !== q.id).map(toInput))} />)}</ul>
          : <p className="text-sm text-muted">{t('followups.course.noQuiz')}</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" onClick={() => setAdding(true)} data-testid="add-question"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('followups.course.addQuestion')}</Button>
          <Button size="sm" variant="secondary" loading={suggest.isPending} disabled={course.modules.length === 0} onClick={() => suggest.mutate()} data-testid="suggest-questions">
            <Sparkles aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('followups.course.suggestQuestions')}
          </Button>
        </div>
      </div>
      {suggested.length > 0 && (
        <div data-testid="suggested">
          <h4 className="mb-1.5 flex items-center gap-2 text-sm font-semibold text-fg"><Badge dot={false} icon={Sparkles}>{t('followups.course.drafted')}</Badge>{t('followups.course.draftedHint')}</h4>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {suggested.map((q) => (
              <div key={q.id} className="flex items-start gap-2">
                <div className="min-w-0 flex-1"><QuestionLine q={q} /></div>
                <span className="flex gap-1 px-2 py-1.5">
                  <Button size="sm" variant="secondary" loading={accept.isPending && accept.variables?.[0] === q.id} onClick={() => accept.mutate([q.id])} data-testid="accept-question">{t('followups.course.accept')}</Button>
                  <Button size="sm" variant="ghost" onClick={() => discard.mutate([q.id])}>{t('followups.course.discard')}</Button>
                </span>
              </div>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" loading={publish.isPending} onClick={() => publish.mutate()} data-testid="course-publish">{t('followups.course.publish')}</Button>
        <span className="text-sm text-muted">{t('followups.course.publishHint', { count: course.learners.length })}</span>
      </div>
      <ErrorNote error={save.error ?? suggest.error ?? accept.error ?? discard.error ?? publish.error} />
      {adding && <QuestionDialog open onClose={() => setAdding(false)} onSave={(q) => save.mutate([...questions.map(toInput), q])} />}
    </div>
  )
}
interface ModuleRow { title: string; body: string }
/** The new-course form: the lessons and the rules. Questions are added to the draft, so the key stays with the owner. */
export function CourseDialog({ open, onClose, extensyvId, people }: { open: boolean; onClose: () => void; extensyvId: string; people: { id: string; name: string }[] }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [title, setTitle] = useState('')
  const [summary, setSummary] = useState('')
  const [modules, setModules] = useState<ModuleRow[]>([{ title: '', body: '' }])
  const [pass, setPass] = useState('70')
  const [attempts, setAttempts] = useState('3')
  const [reveal, setReveal] = useState<RevealMode>('after_pass')
  const [require, setRequire] = useState(true)
  const [due, setDue] = useState('')
  const [learners, setLearners] = useState<string[]>(people.map((p) => p.id))
  const [graders, setGraders] = useState<string[]>([])
  const mods = modules.filter((m) => m.title.trim())
  const ready = title.trim() && mods.length > 0 && learners.length > 0 && Number(pass) >= 1 && Number(pass) <= 100
  const setMod = (i: number, patch: Partial<ModuleRow>) => setModules(modules.map((m, j) => (j === i ? { ...m, ...patch } : m)))
  const create = useMutation({
    mutationFn: () => {
      const body: CourseInput = {
        title: title.trim(), summary: summary.trim(), modules: mods.map((m) => ({ title: m.title.trim(), body: m.body.trim() })), pass_percent: Number(pass),
        max_attempts: Number(attempts) || 0, reveal, require_modules: require, learners, graders, due_at: due ? new Date(due).toISOString() : null,
      }
      return api.createCourse(extensyvId, body)
    },
    onSuccess: () => { toast(t('followups.course.created'), 'success'); onClose() },
    onSettled: refresh,
  })
  return (
    <Dialog open={open} onClose={onClose} size="lg" title={t('followups.course.newTitle')} description={t('followups.course.newBody')}
      footer={<><Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button><Button variant="primary" disabled={!ready} loading={create.isPending} onClick={() => create.mutate()} data-testid="course-create">{t('followups.course.createDraft')}</Button></>}>
      <div className="space-y-4" data-testid="course-form">
        <Field label={t('followups.course.titleLabel')}><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} data-testid="course-title" /></Field>
        <Field label={t('followups.course.summaryLabel')} optional><Textarea rows={2} value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={4000} /></Field>
        <fieldset>
          <legend className="mb-1.5 text-sm font-medium text-fg">{t('followups.course.modules')}</legend>
          <div className="space-y-3">
            {modules.map((m, i) => (
              <div key={i} className="space-y-2 rounded-lg border border-border p-3">
                <div className="flex items-center gap-2">
                  <Input value={m.title} onChange={(e) => setMod(i, { title: e.target.value })} placeholder={t('followups.course.moduleTitle', { n: i + 1 })} aria-label={t('followups.course.moduleTitle', { n: i + 1 })} maxLength={200} data-testid={`module-title-${i}`} />
                  <IconButton aria-label={t('common.remove')} disabled={modules.length <= 1} onClick={() => setModules(modules.filter((_, j) => j !== i))}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
                </div>
                <Textarea rows={4} value={m.body} onChange={(e) => setMod(i, { body: e.target.value })} placeholder={t('followups.course.moduleBody')} aria-label={t('followups.course.moduleBody')} maxLength={40000} data-testid={`module-body-${i}`} />
              </div>
            ))}
          </div>
          <Button size="sm" variant="ghost" className="mt-2" disabled={modules.length >= 40} onClick={() => setModules([...modules, { title: '', body: '' }])}><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('followups.course.addModule')}</Button>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-4">
          <Field label={t('followups.course.passLabel')}><Input type="number" min={1} max={100} value={pass} onChange={(e) => setPass(e.target.value)} className="tabular-nums" /></Field>
          <Field label={t('followups.course.attemptsLabel')} hint={t('followups.course.attemptsHint')}><Input type="number" min={0} max={20} value={attempts} onChange={(e) => setAttempts(e.target.value)} className="tabular-nums" /></Field>
          <Field label={t('followups.course.revealLabel')} className="sm:col-span-2">
            <Select value={reveal} onChange={(e) => setReveal(e.target.value as RevealMode)}>{REVEALS.map((r) => <option key={r} value={r}>{t(`followups.course.reveal.${r}`)}</option>)}</Select>
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('followups.course.dueLabel')} optional><Input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
          <Switch checked={require} onCheckedChange={setRequire} label={t('followups.course.requireModules')} description={t('followups.course.requireModulesHint')} />
        </div>
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-fg">{t('followups.course.learners')}</legend>
          <div className="grid gap-x-4 sm:grid-cols-2">{people.map((p) => <Checkbox key={p.id} label={p.name} checked={learners.includes(p.id)} onChange={(e) => setLearners(e.target.checked ? [...learners, p.id] : learners.filter((x) => x !== p.id))} />)}</div>
        </fieldset>
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-fg">{t('followups.course.graders')}</legend>
          <p className="mb-1 text-sm text-muted">{t('followups.course.gradersHint')}</p>
          <div className="grid gap-x-4 sm:grid-cols-2">{people.map((p) => <Checkbox key={p.id} label={p.name} checked={graders.includes(p.id)} onChange={(e) => setGraders(e.target.checked ? [...graders, p.id] : graders.filter((x) => x !== p.id))} />)}</div>
        </fieldset>
        <ErrorNote error={create.error} />
      </div>
    </Dialog>
  )
}
