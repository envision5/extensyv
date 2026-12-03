import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Check, EyeOff, Sparkles, X } from 'lucide-react'
import { api, browser } from '../../api/client'
import { Badge, Button, Checkbox, ErrorNote, IconButton, Input, Notice, Panel, PanelHeader, Skeleton, Switch, Textarea } from '../ui'
import { VoiceMode } from './VoiceMode'
import { answered, groupFields, move, originTone, requiredLeft, showValue, stepOf } from '../../lib/prep'
import type { PrepDraftField, PrepMode, PrepQuestion, PrepSession } from '../../types'
const MODES: PrepMode[] = ['form', 'chat', 'voice']
function useSession(id: string) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['prep', id], queryFn: () => api.prep(id), retry: false })
  const set = (s?: PrepSession) => { if (s) qc.setQueryData(['prep', id], s); else void qc.invalidateQueries({ queryKey: ['prep', id] }) }
  return { q, set }
}
// ----------------------------------------------------------------------------------------------- sources
function Sources({ id, s, set }: { id: string; s: PrepSession; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const toggle = useMutation({
    mutationFn: (excluded: string[]) => api.patchPrep(id, { exclude: excluded }),
    onSuccess: (r) => set(r),
  })
  const excluded = s.sources.filter((x) => !x.included).map((x) => x.id)
  return (
    <div className="rounded-md border border-border" data-testid="prep-sources">
      <div className="border-b border-border px-3 py-2"><div className="text-sm font-medium text-fg">{t('prep.sources.title')}</div><p className="text-xs text-muted">{t('prep.sources.hint')}</p></div>
      <ul className="divide-y divide-border">
        {s.sources.map((x) => (
          <li key={x.id} className="px-3 py-1.5">
            <Checkbox checked={x.included} disabled={x.always || toggle.isPending} data-testid={`source-${x.id}`}
              label={<span>{x.title} <span className="text-xs text-muted">· {t(`prep.sources.kind.${x.kind}`, { defaultValue: x.kind })}{x.always ? ` · ${t('prep.sources.always')}` : ''}</span></span>}
              onChange={(e) => toggle.mutate(e.target.checked ? excluded.filter((i) => i !== x.id) : [...excluded, x.id])} />
          </li>
        ))}
      </ul>
      <ErrorNote error={toggle.error} />
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- mail
function MailToggle({ id, s, set }: { id: string; s: PrepSession; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const toggle = useMutation({ mutationFn: (on: boolean) => api.patchPrep(id, { mail: on }), onSuccess: (r) => set(r) })
  const connect = useMutation({
    mutationFn: (p: 'google' | 'microsoft') => api.connectMine(p, `/extensyvs/${id}/mandate`, true),
    onSuccess: (r) => browser.go(r.authorize_url),
  })
  if (!s.mail.can_connect.length) return null
  return (
    <div className="space-y-2 rounded-md border border-border p-3" data-testid="prep-mail">
      <div className="text-sm font-medium text-fg">{t('prep.mail.title')}</div>
      {s.mail.connected ? (
        <Switch label={t('prep.mail.toggle')} description={t('prep.mail.hint')} checked={s.mail.enabled} disabled={toggle.isPending}
          onCheckedChange={(on) => toggle.mutate(on)} data-testid="mail-switch" />
      ) : (
        <div className="space-y-2">
          <p className="text-sm text-muted">{t('prep.mail.connectHint')}</p>
          <div className="flex flex-wrap gap-2">
            {s.mail.can_connect.map((p) => <Button key={p} size="sm" loading={connect.isPending && connect.variables === p} onClick={() => connect.mutate(p)} data-testid={`mail-connect-${p}`}>{t('prep.mail.connect', { provider: p === 'google' ? 'Google' : 'Microsoft' })}</Button>)}
          </div>
        </div>
      )}
      {s.mail.enabled && <p className="text-xs text-muted">{t('prep.mail.found', { count: s.mail.count })}</p>}
      <ErrorNote error={toggle.error ?? connect.error} />
    </div>
  )
}// ----------------------------------------------------------------------------------------------- a question
function RankInput({ q, value, onChange }: { q: PrepQuestion; value: string[]; onChange: (v: string[]) => void }) {
  const { t } = useTranslation()
  return (
    <div>
      <p className="mb-1 text-xs text-muted">{t('prep.rank.hint')}</p>
      <ol className="divide-y divide-border rounded-md border border-border" data-testid="rank">
        {value.map((o, i) => (
          <li key={o} className="flex items-center gap-2 py-1 pr-1 pl-3 text-base">
            <span className="w-4 text-right text-sm text-faint tabular-nums">{i + 1}</span><span className="flex-1 capitalize text-fg">{o}</span>
            <IconButton size="sm" disabled={i === 0} aria-label={`${o} ↑`} onClick={() => onChange(move(value, i, i - 1))}><ArrowUp aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
            <IconButton size="sm" disabled={i === value.length - 1} aria-label={`${o} ↓`} onClick={() => onChange(move(value, i, i + 1))}><ArrowDown aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
          </li>
        ))}
      </ol>
      <span className="sr-only">{q.text}</span>
    </div>
  )
}
function QuestionForm({ id, s, q, set }: { id: string; s: PrepSession; q: PrepQuestion; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const prior = s.answers[q.id]
  const [text, setText] = useState(typeof prior === 'string' || typeof prior === 'number' ? String(prior) : '')
  const [rank, setRank] = useState<string[]>(Array.isArray(prior) ? (prior as string[]) : q.options)
  useEffect(() => { setText(typeof prior === 'string' || typeof prior === 'number' ? String(prior) : ''); setRank(Array.isArray(prior) ? (prior as string[]) : q.options) }, [q.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const send = useMutation({ mutationFn: (v: unknown) => api.answerPrep(id, q.id, v), onSuccess: (r) => { set(r); setText('') } })
  const n = s.questions.findIndex((x) => x.id === q.id) + 1
  const submit = () => send.mutate(q.type === 'rank' ? rank : text)
  return (
    <form className="space-y-3" data-testid="prep-question" data-question={q.id} onSubmit={(e) => { e.preventDefault(); submit() }}>
      <div className="text-xs text-muted tabular-nums">{t('prep.question.of', { n, total: s.questions.length })}{q.topic ? ` · ${q.topic}` : ''}</div>
      <h3 className="text-lg font-semibold text-fg">{q.text}</h3>
      {q.type === 'rank' ? <RankInput q={q} value={rank} onChange={setRank} />
        : q.type === 'number' ? <Input inputMode="decimal" value={text} onChange={(e) => setText(e.target.value)} placeholder={t('prep.numberPlaceholder')} aria-label={q.text} data-testid="prep-answer" className="max-w-xs tabular-nums" />
        : <Textarea rows={q.type === 'notes' ? 4 : 3} value={text} onChange={(e) => setText(e.target.value)} placeholder={t('prep.textPlaceholder')} aria-label={q.text} data-testid="prep-answer" />}
      {!q.required && <p className="text-xs text-muted">{t('prep.question.optional')}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" loading={send.isPending} disabled={q.type !== 'rank' && q.required && !text.trim()} data-testid="prep-next">{t('prep.question.next')}</Button>
        {!q.required && <Button type="button" loading={send.isPending} onClick={() => send.mutate(null)} data-testid="prep-skip">{q.type === 'notes' ? t('prep.question.nothingElse') : t('prep.question.skip')}</Button>}
      </div>
      <ErrorNote error={send.error} />
    </form>
  )
}
function Answers({ id, s, set }: { id: string; s: PrepSession; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const reopen = useMutation({ mutationFn: (q: PrepQuestion) => api.answerPrep(id, q.id, q.required ? s.answers[q.id] : null), onSuccess: (r) => set(r) })
  const done = s.questions.filter((q) => q.id in s.answers)
  if (!done.length) return null
  return (
    <div>
      <button type="button" className="text-sm text-muted underline" onClick={() => setOpen((v) => !v)}>{t('prep.question.back')} ({answered(s)})</button>
      {open && <ul className="mt-2 space-y-1 text-sm text-muted">{done.map((q) => <li key={q.id}><span className="text-fg">{q.text}</span> — {Array.isArray(s.answers[q.id]) ? (s.answers[q.id] as string[]).join(' › ') : String(s.answers[q.id] ?? '—')}</li>)}</ul>}
      <ErrorNote error={reopen.error} />
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- chat
function ChatPane({ id, s, set }: { id: string; s: PrepSession; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const [msg, setMsg] = useState('')
  const send = useMutation({ mutationFn: (m: string) => api.chatPrep(id, m, 'chat'), onSuccess: (r) => { set(r.session); setMsg('') } })
  const history = s.transcript
  return (
    <div className="space-y-3" data-testid="prep-chat">
      <ol className="max-h-72 space-y-2 overflow-y-auto rounded-md border border-border bg-subtle/40 p-3" aria-live="polite">
        {history.length === 0 && s.current && <li className="text-base text-fg"><span className="font-medium">{t('prep.chat.assistant')}:</span> {s.current.text}</li>}
        {history.map((m, i) => <li key={i} className={m.role === 'person' ? 'text-right text-base text-fg' : 'text-base text-fg'}><span className="font-medium">{m.role === 'person' ? t('prep.chat.you') : t('prep.chat.assistant')}:</span> {m.text}</li>)}
      </ol>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (msg.trim()) send.mutate(msg.trim()) }}>
        <Input value={msg} onChange={(e) => setMsg(e.target.value)} placeholder={t('prep.chat.placeholder')} aria-label={t('prep.chat.placeholder')} data-testid="prep-chat-input" />
        <Button type="submit" variant="primary" loading={send.isPending} disabled={!msg.trim()} data-testid="prep-chat-send">{t('prep.chat.send')}</Button>
      </form>
      <ErrorNote error={send.error} />
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- draft and readback
function DraftView({ id, s, set }: { id: string; s: PrepSession; set: (s?: PrepSession) => void }) {
  const { t } = useTranslation()
  const accept = useMutation({ mutationFn: (a: Record<string, boolean>) => api.acceptPrep(id, a), onSuccess: (r) => set(r) })
  const readback = useMutation({ mutationFn: () => api.readbackPrep(id), onSuccess: () => set() })
  const groups = groupFields(s.draft!.fields)
  const label = (f: PrepDraftField) => f.field === 'term_limit' ? t('prep.draft.months', { n: f.value }) : showValue(f)
  return (
    <div className="space-y-4" data-testid="prep-draft">
      <div><h3 className="text-lg font-semibold text-fg">{t('prep.draft.title')}</h3><p className="text-sm text-muted">{t('prep.draft.hint')}</p></div>
      {groups.map((g) => (
        <section key={g.field}>
          <h4 className="text-sm font-medium text-fg">{t(`prep.draft.field.${g.field}`)}</h4>
          <ul className="mt-1 divide-y divide-border rounded-md border border-border">
            {g.items.map((f) => (
              <li key={f.id} className="px-3 py-1.5" data-testid={`draft-${f.id}`} data-origin={f.origin}>
                <Checkbox checked={f.accepted} disabled={accept.isPending} onChange={(e) => accept.mutate({ [f.id]: e.target.checked })}
                  label={<span>{label(f)} <Badge tone={originTone[f.origin]} dot={false} className="ml-1 align-middle">{t(`prep.draft.origin.${f.origin}`)}</Badge>
                    <span className="block text-xs text-muted">{f.source}</span></span>} />
              </li>
            ))}
          </ul>
        </section>
      ))}
      <ErrorNote error={accept.error ?? readback.error} />
      <Button variant="primary" loading={readback.isPending} onClick={() => readback.mutate()} data-testid="prep-readback">{t('prep.draft.readback')}</Button>
    </div>
  )
}
function ReadbackView({ id, s, set, onConfirmed }: { id: string; s: PrepSession; set: (s?: PrepSession) => void; onConfirmed: () => void }) {
  const { t } = useTranslation()
  const [back, setBack] = useState(false)
  const rb = s.readback!
  const mark = useMutation({
    mutationFn: (v: { sid: string; ok: boolean }) => api.markPrep(id, v.sid, v.ok),
    onSuccess: (r) => { setBack(!r.ok); set() },
  })
  const confirm = useMutation({ mutationFn: () => api.confirmPrep(id), onSuccess: () => { set(); onConfirmed() } })
  const left = rb.scenarios.filter((x) => x.ok !== true).length
  return (
    <div className="space-y-4" data-testid="prep-readback-view">
      <div><h3 className="text-lg font-semibold text-fg">{t('prep.readback.title')}</h3><p className="mt-1 text-base text-fg" data-testid="readback-summary">{rb.summary}</p></div>
      <div><h4 className="text-sm font-medium text-fg">{t('prep.readback.cases')}</h4><p className="text-sm text-muted">{t('prep.readback.casesHint')}</p></div>
      <ul className="space-y-2">
        {rb.scenarios.map((sc) => (
          <li key={sc.id} className="rounded-md border border-border p-3" data-testid={`case-${sc.id}`}>
            <p className="text-base text-fg">{sc.prompt}</p>
            <p className="mt-0.5 text-base text-muted">→ {sc.agent_would}</p>
            <div className="mt-2 flex items-center gap-2">
              {sc.ok === true ? <Badge tone="success" icon={Check}>{t('prep.readback.rightDone')}</Badge> : (
                <>
                  <Button size="sm" loading={mark.isPending && mark.variables?.sid === sc.id && mark.variables.ok} onClick={() => mark.mutate({ sid: sc.id, ok: true })} data-testid="case-right">{t('prep.readback.right')}</Button>
                  <Button size="sm" variant="secondary" loading={mark.isPending && mark.variables?.sid === sc.id && !mark.variables.ok} onClick={() => mark.mutate({ sid: sc.id, ok: false })} data-testid="case-wrong"><X aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('prep.readback.wrong')}</Button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      {back && <Notice tone="info" role="status">{t('prep.readback.wrongBack')}</Notice>}
      <ErrorNote error={mark.error ?? confirm.error} />
      <div className="space-y-1">
        <Button variant="primary" disabled={left > 0} loading={confirm.isPending} onClick={() => confirm.mutate()} data-testid="prep-confirm">{t('prep.readback.confirm')}</Button>
        <p className="text-xs text-muted">{left > 0 ? t('prep.readback.left', { count: left }) : t('prep.readback.confirmHint')}</p>
      </div>
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- the wizard
/** Guided preparation, above the mandate form. It drafts; the person confirms, and locks the mandate themselves. */
export function PrepWizard({ extensyvId, onConfirmed }: { extensyvId: string; onConfirmed: () => void }) {
  const { t } = useTranslation()
  const { q, set } = useSession(extensyvId)
  const [mode, setMode] = useState<PrepMode>('form')
  const [skipped, setSkipped] = useState(false)
  const start = useMutation({ mutationFn: () => api.startPrep(extensyvId, mode), onSuccess: (s) => set(s) })
  const switchMode = useMutation({ mutationFn: (m: PrepMode) => api.patchPrep(extensyvId, { mode: m }), onSuccess: (s) => set(s) })
  const discard = useMutation({ mutationFn: () => api.discardPrep(extensyvId), onSuccess: () => set() })
  const draft = useMutation({ mutationFn: () => api.draftPrep(extensyvId), onSuccess: (s) => set(s) })
  if (skipped) return null
  if (q.isPending) return <Panel><div className="p-5"><Skeleton className="h-5 w-64" /></div></Panel>
  if (q.error) return null  // the endpoint is missing or the Extensyv is locked: the plain form is all there is
  const s = q.data
  const step = stepOf(s)
  const modes = MODES
  const current = s.current
  return (
    <Panel data-testid="prep-wizard" data-step={step}>
      <PanelHeader title={<span className="flex items-center gap-2"><Sparkles aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('prep.title')}</span>}
        action={step !== 'start' && step !== 'confirmed' && <Button size="sm" variant="ghost" loading={discard.isPending} onClick={() => discard.mutate()} data-testid="prep-discard">{t('prep.discard')}</Button>} />
      <div className="space-y-4 p-5">
        <p className="flex items-start gap-2 text-sm text-muted"><EyeOff aria-hidden className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.5} />{t('prep.private')}</p>
        {step === 'start' && (
          <div className="space-y-3">
            <p className="text-base text-fg">{t('prep.lead')}</p>
            <div role="radiogroup" aria-label={t('prep.mode.label')} className="flex flex-wrap gap-2">
              {modes.map((m) => (
                <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)} data-testid={`prep-mode-${m}`}
                  className={`rounded-md border px-3 py-2 text-left text-sm ${mode === m ? 'border-fg bg-selected' : 'border-border hover:bg-hover'}`}>
                  <span className="block font-medium text-fg">{t(`prep.mode.${m}`)}</span><span className="text-muted">{t(`prep.modeHint.${m}`)}</span>
                </button>
              ))}
            </div>
            <ErrorNote error={start.error} />
            <div className="flex gap-2">
              <Button variant="primary" loading={start.isPending} onClick={() => start.mutate()} data-testid="prep-start">{t('prep.start')}</Button>
              <Button variant="ghost" onClick={() => setSkipped(true)} data-testid="prep-skip-all">{t('prep.skip')}</Button>
            </div>
          </div>
        )}
        {step === 'questions' && (
          <div className="space-y-4">
            {s.plan_note && <Notice tone="warning">{s.plan_note}</Notice>}
            <div role="radiogroup" aria-label={t('prep.mode.label')} className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
              {modes.map((m) => (
                <button key={m} type="button" role="radio" aria-checked={s.mode === m} onClick={() => switchMode.mutate(m)} data-testid={`switch-${m}`}
                  className={`h-7 rounded-sm px-3 text-sm ${s.mode === m ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg'}`}>{t(`prep.mode.${m}`)}</button>
              ))}
            </div>
            <Sources id={extensyvId} s={s} set={set} />
            <MailToggle id={extensyvId} s={s} set={set} />
            {s.mode === 'chat' ? <ChatPane id={extensyvId} s={s} set={set} />
              : s.mode === 'voice' ? <VoiceMode id={extensyvId} session={s} refresh={set} />
              : current ? <QuestionForm key={current.id} id={extensyvId} s={s} q={current} set={set} /> : null}
            {requiredLeft(s).length === 0 && (
              <div className="space-y-2">
                <ErrorNote error={draft.error} />
                <Button variant="primary" loading={draft.isPending} onClick={() => draft.mutate()} data-testid="prep-draft-button">{t('prep.draft.button')}</Button>
              </div>
            )}
            <Answers id={extensyvId} s={s} set={set} />
          </div>
        )}
        {step === 'draft' && <DraftView id={extensyvId} s={s} set={set} />}
        {step === 'readback' && <ReadbackView id={extensyvId} s={s} set={set} onConfirmed={onConfirmed} />}
        {step === 'confirmed' && (
          <Notice tone="success" role="status" data-testid="prep-done"><span className="font-medium">{t('prep.done.title')}.</span> {t('prep.done.body')}</Notice>
        )}
      </div>
    </Panel>
  )
}
