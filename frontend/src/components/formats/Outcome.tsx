import { useState, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  ArrowRight, CalendarCheck, CalendarX, Check, CircleAlert, CircleCheck, CircleHelp, Hourglass, MessageSquareQuote, Plus,
  ThumbsDown, ThumbsUp, Users, Wrench, X,
} from 'lucide-react'
import { api } from '../../api/client'
import { currency, day, fullDate, num } from '../../lib/format'
import type { ActionItemInput, LedgerEvent, Outcome, Promotion, ShortlistOption } from '../../types'
import {
  Avatar, Badge, Button, EmptyState, ErrorNote, Field, IconButton, Input, Notice, Panel, PanelHeader, RelTime, Select,
  TABLE, TBODY, TD, TH, THEAD, Textarea, cn, useToast,
} from '../ui'

export interface OutcomeCtx {
  extensyvId: string
  me: string
  isOwner: boolean
  /** the Extensyv takes input (not closed, outcome not approved) */
  open: boolean
  nameOf: (uid: string | null | undefined) => string
  people: { id: string; name: string }[]
  decisions?: { id: string; title: string }[]
  /** ledger events for the live-conversation recommendation and its booking */
  ledger?: LedgerEvent[]
}

function useOutcomeMutation<V>(fn: (v: V) => Promise<unknown>, done?: string) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => { if (done) toast(done, 'success') },
    onSettled: () => {
      for (const k of ['outcome', 'format', 'extensyv', 'extensyvs', 'action-items', 'decisions']) qc.invalidateQueries({ queryKey: [k] })
    },
  })
}

const Bullets = ({ items, empty }: { items: ReactNode[]; empty: string }) =>
  items.length ? <ul className="space-y-1.5">{items.map((x, i) => <li key={i} className="flex gap-2 text-base text-fg"><span aria-hidden className="mt-2 h-1 w-1 shrink-0 rounded-full bg-faint" />{x}</li>)}</ul>
    : <p className="text-sm text-muted">{empty}</p>

function Block({ title, count, children, className }: { title: ReactNode; count?: number; children: ReactNode; className?: string }) {
  return (
    <section className={cn('min-w-0', className)}>
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-fg">{title}{count != null && <span className="text-xs font-normal text-muted tabular-nums">{num(count)}</span>}</h3>
      {children}
    </section>
  )
}

function Promotions({ items }: { items?: Promotion[] }) {
  const { t } = useTranslation()
  if (!items?.length) return null
  return (
    <ul className="space-y-1" data-testid="promotions">
      {items.map((p) => (
        <li key={p.decision_id}>
          <Link to={`/extensyvs/${p.extensyv_id}/room?d=${p.decision_id}`} className="inline-flex items-center gap-1.5 text-sm text-fg hover:underline">
            <CircleCheck aria-hidden className="h-4 w-4 text-success" strokeWidth={1.5} />
            {t(p.target === 'same' ? 'formats.promote.doneSame' : 'formats.promote.doneNew')} <RelTime iso={p.at} className="text-muted" />
            <ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />
          </Link>
        </li>
      ))}
    </ul>
  )
}

/* ---------------------------------------------------------------- brainstorm: shortlist */

export function ShortlistView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const options: ShortlistOption[] = p.options ?? []
  const supporterName = (u: string) => p.supporter_names?.[u] ?? ctx.nameOf(u)
  const [picked, setPicked] = useState<string[]>(() => options.map((x) => x.id))
  const [target, setTarget] = useState<'new' | 'same'>('new')
  const promote = useOutcomeMutation(() => api.promoteOutcome(ctx.extensyvId, { option_ids: picked, target }), t('formats.promote.started'))
  const canPromote = ctx.isOwner && picked.length >= 2
  return (
    <div className="space-y-5" data-testid="outcome-shortlist">
      {p.problem && <p className="max-w-[72ch] text-md text-fg"><span className="text-muted">{t('formats.shortlist.problem')} </span>{p.problem}</p>}
      {p.summary && <p className="max-w-[72ch] text-base text-muted">{p.summary}</p>}
      <ol className="divide-y divide-border rounded-lg border border-border">
        {options.map((x, i) => (
          <li key={x.id} className="grid gap-3 px-4 py-3 sm:grid-cols-[auto_minmax(0,1fr)_minmax(0,16rem)]" data-testid="shortlist-option">
            <span className="flex items-start gap-2.5">
              {ctx.isOwner && (
                <input
                  type="checkbox" className="mt-1 h-4 w-4 accent-accent" checked={picked.includes(x.id)} aria-label={t('formats.shortlist.pick', { label: x.label })}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, x.id] : picked.filter((y) => y !== x.id))}
                />
              )}
              <span className="mt-0.5 w-5 text-right text-sm text-muted tabular-nums">{i + 1}</span>
            </span>
            <div className="min-w-0">
              <p className="text-base font-medium text-fg">{x.label}</p>
              {x.detail && <p className="mt-0.5 text-sm text-muted">{x.detail}</p>}
              {x.supporters.length > 0 && (
                <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  <Users aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{t('formats.shortlist.supporters')}
                  {x.supporters.map((u) => <span key={u} className="inline-flex items-center gap-1 text-fg"><Avatar name={supporterName(u)} agent userId={u} size="xs" />{supporterName(u)}</span>)}
                </p>
              )}
            </div>
            <div className="min-w-0">
              <p className="text-xs font-medium text-muted">{t('formats.shortlist.risks')}</p>
              {x.risks.length
                ? <ul className="mt-1 space-y-1">{x.risks.map((r, j) => <li key={j} className="flex gap-1.5 text-sm text-fg"><CircleAlert aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />{r}</li>)}</ul>
                : <p className="mt-1 text-sm text-faint">{t('formats.shortlist.noRisks')}</p>}
            </div>
          </li>
        ))}
      </ol>
      {p.live_conversation_flags?.length > 0 && (
        <Notice tone="info">{t('formats.shortlist.liveFlag', { count: p.live_conversation_flags.length })} {p.live_conversation_flags.map((f: { reason: string }) => f.reason).filter(Boolean).join(' · ')}</Notice>
      )}
      <Promotions items={p.promotions} />
      {ctx.isOwner && (
        <div className="flex flex-wrap items-end gap-3 rounded-md border border-border bg-subtle/50 p-3">
          <Field label={t('formats.promote.target')}>
            <Select value={target} onChange={(e) => setTarget(e.target.value as 'new' | 'same')} className="w-56">
              <option value="new">{t('formats.promote.targetNew')}</option>
              <option value="same">{t('formats.promote.targetSame')}</option>
            </Select>
          </Field>
          <Button variant="primary" disabled={!canPromote} loading={promote.isPending} onClick={() => promote.mutate(undefined)} data-testid="promote">
            {t('formats.promote.button', { count: picked.length })}
          </Button>
          <p className="basis-full text-xs text-muted">{picked.length < 2 ? t('formats.promote.needTwo') : t('formats.promote.hint')}</p>
          <div className="basis-full empty:hidden"><ErrorNote error={promote.error} /></div>
        </div>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- status: digest */

export function DigestView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const promote = useOutcomeMutation((item_id: string) => api.promoteOutcome(ctx.extensyvId, { item_id, target: 'new' }), t('formats.promote.started'))
  const promoted = new Set((p.promotions ?? []).map((x: Promotion) => x.item_id))
  return (
    <div className="space-y-6" data-testid="outcome-digest">
      {p.summary && <p className="max-w-[72ch] text-md text-fg">{p.summary}</p>}
      <div className="grid gap-6 lg:grid-cols-2">
        <Block title={t('formats.digest.highlights')} count={p.highlights?.length}>
          <Bullets items={(p.highlights ?? []).map((h: string) => h)} empty={t('formats.digest.none')} />
        </Block>
        <Block title={t('formats.digest.blockers')} count={p.blockers?.length}>
          {(p.blockers ?? []).length ? (
            <ul className="space-y-2">
              {p.blockers.map((b: { text: string; owner_id?: string | null }, i: number) => (
                <li key={i} className="flex gap-2 text-base text-fg" data-testid="digest-blocker">
                  <Hourglass aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-warning" strokeWidth={1.5} />
                  <span className="min-w-0">{b.text}{b.owner_id && <span className="ml-1.5 text-sm text-muted">· {t('formats.digest.unblocks', { name: ctx.nameOf(b.owner_id) })}</span>}</span>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted">{t('formats.digest.noBlockers')}</p>}
        </Block>
      </div>
      <Block title={t('formats.digest.decisionsNeeded')} count={p.decisions_needed?.length}>
        {(p.decisions_needed ?? []).length ? (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {p.decisions_needed.map((d: { id: string; title: string; options: string[]; raised_by?: string | null }) => (
              <li key={d.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5" data-testid="decision-needed">
                <div className="min-w-0 flex-1">
                  <p className="font-medium text-fg">{d.title}</p>
                  <p className="text-sm text-muted">{(d.options?.length ? d.options : [t('common.yes'), t('common.no')]).join(' · ')}{d.raised_by && ` · ${t('formats.digest.raisedBy', { name: ctx.nameOf(d.raised_by) })}`}</p>
                </div>
                {promoted.has(d.id)
                  ? <Badge tone="success">{t('formats.promote.promoted')}</Badge>
                  : ctx.isOwner && <Button size="sm" onClick={() => promote.mutate(d.id)} loading={promote.isPending && promote.variables === d.id}>{t('formats.promote.toDecision')}</Button>}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-muted">{t('formats.digest.noDecisions')}</p>}
        <div className="mt-2 empty:hidden"><ErrorNote error={promote.error} /></div>
      </Block>
      {(p.updates ?? []).length > 0 && (
        <Block title={t('formats.digest.updates')} count={p.updates.length}>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {p.updates.map((u: { user_id: string; name: string; posted: boolean; summary: string; asks: string[] }) => (
              <li key={u.user_id} className="flex gap-3 px-4 py-2.5">
                <Avatar name={u.name} agent={!u.posted} userId={u.user_id} size="sm" />
                <div className="min-w-0 text-sm">
                  <p className="text-fg"><span className="font-medium">{u.name}</span> <span className="text-muted">· {u.posted ? t('formats.digest.posted') : t('formats.digest.compiled')}</span></p>
                  <p className="text-fg">{u.summary}</p>
                  {u.asks?.length > 0 && <p className="mt-0.5 text-muted">{t('formats.digest.asks')}: {u.asks.join('; ')}</p>}
                </div>
              </li>
            ))}
          </ul>
        </Block>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- prioritization: ranking */

interface RankRow { rank: number; item_id: string; label: string; cost?: number | null; points: number; mean_score: number; funded: boolean; reasons?: { name: string; score: number; reason: string }[] }

export function RankingView({ o }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const rows: RankRow[] = p.ranked ?? []
  const [open, setOpen] = useState<string | null>(null)
  const max = Math.max(...rows.map((r) => r.points), 1)
  return (
    <div className="space-y-4" data-testid="outcome-ranking">
      {p.summary && <p className="max-w-[72ch] text-md text-fg">{p.summary}</p>}
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-border bg-border sm:grid-cols-4 [&>div]:bg-panel [&>div]:px-4 [&>div]:py-2.5">
        <div><dt className="text-xs text-muted">{t('formats.ranking.funded')}</dt><dd className="text-lg font-semibold text-fg tabular-nums">{num((p.funded ?? []).length)} / {num(rows.length)}</dd></div>
        <div><dt className="text-xs text-muted">{t('formats.ranking.budget')}</dt><dd className="text-lg font-semibold text-fg tabular-nums">{p.budget != null ? currency(p.budget) : t('formats.ranking.noBudget')}</dd></div>
        <div><dt className="text-xs text-muted">{t('formats.ranking.spent')}</dt><dd className="text-lg font-semibold text-fg tabular-nums">{currency(p.total_cost)}</dd></div>
        <div><dt className="text-xs text-muted">{t('formats.ranking.remaining')}</dt><dd className="text-lg font-semibold text-fg tabular-nums">{p.remaining != null ? currency(p.remaining) : '—'}</dd></div>
      </dl>
      {/* phones: one stacked row per item (rank, label, score, cost, funded); the table from 640px */}
      <ol className="divide-y divide-border rounded-lg border border-border sm:hidden" aria-label={t('formats.ranking.caption')} data-testid="ranking-list">
        {rows.map((r) => (
          <li key={r.item_id} className="px-3 py-2.5" data-testid="ranking-item">
            <div className="flex items-start gap-2.5">
              <span className="w-5 shrink-0 pt-px text-right text-sm text-muted tabular-nums">{r.rank}</span>
              <div className="min-w-0 flex-1">
                <div className="flex items-start justify-between gap-2">
                  <button type="button" className={cn('min-w-0 text-left font-medium hover:underline', r.funded ? 'text-fg' : 'text-muted')} aria-expanded={open === r.item_id} onClick={() => setOpen(open === r.item_id ? null : r.item_id)}>{r.label}</button>
                  {r.funded ? <Badge tone="success" icon={Check} className="shrink-0">{t('formats.ranking.yes')}</Badge> : <Badge className="shrink-0">{t('formats.ranking.no')}</Badge>}
                </div>
                <div className="mt-1 flex items-center gap-2 text-sm">
                  <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle" aria-hidden><span className="block h-full rounded-full bg-fg/70" style={{ width: `${(r.points / max) * 100}%` }} /></span>
                  <span className="text-fg tabular-nums"><span className="sr-only">{t('formats.ranking.score')} </span>{num(r.points, { maximumFractionDigits: 1 })}</span>
                  <span aria-hidden className="text-faint">·</span>
                  <span className="text-muted tabular-nums"><span className="sr-only">{t('formats.ranking.cost')} </span>{r.cost != null ? currency(r.cost) : '—'}</span>
                </div>
                {open === r.item_id && r.reasons && (
                  <ul className="mt-1.5 space-y-1 text-sm">
                    {r.reasons.map((x, i) => <li key={i} className="text-muted"><span className="text-fg">{x.name}</span> · <span className="tabular-nums">{x.score}/5</span>{x.reason && ` · ${x.reason}`}</li>)}
                  </ul>
                )}
              </div>
            </div>
          </li>
        ))}
      </ol>
      <div className="overflow-x-auto rounded-lg border border-border max-sm:hidden">
        <table className={TABLE}>
          <caption className="sr-only">{t('formats.ranking.caption')}</caption>
          <thead className={THEAD}>
            <tr>
              <th scope="col" className={cn(TH, 'w-12 text-right')}>#</th>
              <th scope="col" className={TH}>{t('formats.ranking.item')}</th>
              <th scope="col" className={cn(TH, 'w-40')}>{t('formats.ranking.score')}</th>
              <th scope="col" className={cn(TH, 'w-24 text-right')}>{t('formats.ranking.mean')}</th>
              <th scope="col" className={cn(TH, 'w-28 text-right')}>{t('formats.ranking.cost')}</th>
              <th scope="col" className={cn(TH, 'w-28')}>{t('formats.ranking.fundedCol')}</th>
            </tr>
          </thead>
          <tbody className={TBODY}>
            {rows.map((r) => (
              <tr key={r.item_id} className={cn('align-middle', !r.funded && 'text-muted')} data-testid="ranking-row">
                <td className={cn(TD, 'text-right tabular-nums text-muted')}>{r.rank}</td>
                <td className={TD}>
                  <button type="button" className="text-left font-medium text-fg hover:underline" aria-expanded={open === r.item_id} onClick={() => setOpen(open === r.item_id ? null : r.item_id)}>{r.label}</button>
                  {open === r.item_id && r.reasons && (
                    <ul className="mt-1.5 space-y-1 text-sm">
                      {r.reasons.map((x, i) => <li key={i} className="text-muted"><span className="text-fg">{x.name}</span> · <span className="tabular-nums">{x.score}/5</span>{x.reason && ` · ${x.reason}`}</li>)}
                    </ul>
                  )}
                </td>
                <td className={TD}>
                  <span className="flex items-center gap-2">
                    <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle" aria-hidden><span className="block h-full rounded-full bg-fg/70" style={{ width: `${(r.points / max) * 100}%` }} /></span>
                    <span className="w-10 text-right text-sm text-fg tabular-nums">{num(r.points, { maximumFractionDigits: 1 })}</span>
                  </span>
                </td>
                <td className={cn(TD, 'text-right tabular-nums')}>{num(r.mean_score, { maximumFractionDigits: 1 })}</td>
                <td className={cn(TD, 'text-right tabular-nums')}>{r.cost != null ? currency(r.cost) : '—'}</td>
                <td className={TD}>{r.funded ? <Badge tone="success" icon={Check}>{t('formats.ranking.yes')}</Badge> : <Badge>{t('formats.ranking.no')}</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">{t('formats.ranking.method', { weight: num(p.decider_weight ?? 2, { maximumFractionDigits: 1 }) })}</p>
    </div>
  )
}

/* ---------------------------------------------------------------- alignment */

interface QA { question_id: string; type: 'question' | 'concern'; raised_by: string; raised_by_name: string; text: string; answer: string | null; answered_at: string | null }

function AnswerForm({ q, ctx }: { q: QA; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const answer = useOutcomeMutation(() => api.answerQuestion(ctx.extensyvId, q.question_id, text.trim()), t('formats.alignment.answered'))
  return (
    <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) answer.mutate(undefined) }}>
      <label className="sr-only" htmlFor={`ans-${q.question_id}`}>{t('formats.alignment.yourAnswer')}</label>
      <Input id={`ans-${q.question_id}`} value={text} onChange={(e) => setText(e.target.value)} placeholder={t('formats.alignment.answerPlaceholder')} className="min-w-56 flex-1" data-testid="answer-input" />
      <Button type="submit" size="md" disabled={!text.trim()} loading={answer.isPending} data-testid="answer-send">{t('formats.alignment.answer')}</Button>
      <div className="basis-full empty:hidden"><ErrorNote error={answer.error} /></div>
    </form>
  )
}

function AckForm({ ctx, current }: { ctx: OutcomeCtx; current?: { status: string; note: string } }) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<'understood' | 'disagree'>((current?.status as 'understood' | 'disagree') ?? 'understood')
  const [note, setNote] = useState(current?.note ?? '')
  const ack = useOutcomeMutation(() => api.acknowledge(ctx.extensyvId, status, note.trim()), t('formats.alignment.acked'))
  return (
    <form className="space-y-3 rounded-md border border-border bg-subtle/50 p-3" onSubmit={(e) => { e.preventDefault(); ack.mutate(undefined) }} data-testid="ack-form">
      <div role="radiogroup" aria-label={t('formats.alignment.yourAck')} className="flex flex-wrap gap-2">
        {(['understood', 'disagree'] as const).map((s) => (
          <button key={s} type="button" role="radio" aria-checked={status === s} onClick={() => setStatus(s)}
            className={cn('inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-base pointer-coarse:h-11', status === s ? 'border-fg bg-panel font-medium text-fg shadow-panel' : 'border-border-strong bg-panel text-muted hover:text-fg')}>
            {s === 'understood' ? <ThumbsUp aria-hidden className="h-4 w-4" strokeWidth={1.5} /> : <ThumbsDown aria-hidden className="h-4 w-4" strokeWidth={1.5} />}
            {t(`formats.alignment.${s}`)}
          </button>
        ))}
      </div>
      <Field label={status === 'disagree' ? t('formats.alignment.disagreeWhat') : t('formats.alignment.note')} optional={status !== 'disagree'}>
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <Button type="submit" variant="primary" loading={ack.isPending} disabled={status === 'disagree' && !note.trim()} data-testid="ack-send">{t('formats.alignment.send')}</Button>
      <ErrorNote error={ack.error} />
    </form>
  )
}

export function AlignmentView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const qa: QA[] = p.qa ?? []
  const acks: { user_id: string; name: string; status: string; note: string; at: string }[] = p.acknowledgments ?? []
  const mine = acks.find((a) => a.user_id === ctx.me)
  const pending: string[] = p.pending_acknowledgments ?? []
  return (
    <div className="space-y-6" data-testid="outcome-alignment">
      <Notice tone={p.aligned ? 'success' : 'warning'}>{p.aligned ? t('formats.alignment.aligned') : t('formats.alignment.notAligned', { questions: p.open_questions ?? 0, pending: pending.length })}</Notice>
      {p.briefing && (
        <Block title={t('formats.alignment.briefing')}>
          <p className="max-w-[72ch] whitespace-pre-wrap text-base text-fg">{p.briefing}</p>
        </Block>
      )}
      <Block title={t('formats.alignment.qa')} count={qa.length}>
        {qa.length ? (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {qa.map((q) => (
              <li key={q.question_id} className="px-4 py-3" data-testid="qa-item">
                <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
                  <Badge tone={q.type === 'concern' ? 'warning' : 'info'} icon={q.type === 'concern' ? CircleAlert : CircleHelp}>{t(`formats.alignment.${q.type}`)}</Badge>
                  <span className="inline-flex items-center gap-1.5"><Avatar name={q.raised_by_name} agent userId={q.raised_by} size="xs" />{t('formats.alignment.agentOf', { name: q.raised_by_name })}</span>
                </p>
                <p className="mt-1.5 text-base text-fg">{q.text}</p>
                {q.answer
                  ? <p className="mt-2 rounded-md bg-subtle px-3 py-2 text-base text-fg"><span className="text-muted">{t('formats.alignment.ownerAnswered')} </span>{q.answer}</p>
                  : ctx.isOwner && ctx.open ? <AnswerForm q={q} ctx={ctx} /> : <p className="mt-1.5 text-sm text-muted">{t('formats.alignment.awaitingAnswer')}</p>}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-muted">{t('formats.alignment.noQuestions')}</p>}
      </Block>
      <Block title={t('formats.alignment.acks')} count={acks.length}>
        <ul className="divide-y divide-border rounded-lg border border-border" data-testid="ack-list">
          {acks.map((a) => (
            <li key={a.user_id} className="flex items-start gap-3 px-4 py-2.5">
              <Avatar name={a.name} size="sm" />
              <div className="min-w-0 flex-1 text-sm">
                <p className="flex flex-wrap items-center gap-2"><span className="font-medium text-fg">{a.name}</span>
                  <Badge tone={a.status === 'understood' ? 'success' : 'danger'}>{t(`formats.alignment.${a.status}`)}</Badge>
                  <RelTime iso={a.at} className="text-xs text-muted" /></p>
                {a.note && <p className="mt-0.5 text-fg">{a.note}</p>}
              </div>
            </li>
          ))}
          {pending.map((u) => (
            <li key={u} className="flex items-center gap-3 px-4 py-2.5 text-sm">
              <Avatar name={ctx.nameOf(u)} size="sm" /><span className="flex-1 text-fg">{ctx.nameOf(u)}</span><Badge icon={Hourglass}>{t('formats.alignment.pending')}</Badge>
            </li>
          ))}
        </ul>
      </Block>
      {ctx.open && <Block title={mine ? t('formats.alignment.changeAck') : t('formats.alignment.yourAck')}><AckForm ctx={ctx} current={mine} /></Block>}
    </div>
  )
}

/* ---------------------------------------------------------------- retro */

const COLUMNS = [
  { key: 'went_well', icon: ThumbsUp }, { key: 'went_badly', icon: ThumbsDown }, { key: 'change', icon: Wrench },
] as const

export function RetroView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const name = (u: string) => p.names?.[u] ?? ctx.nameOf(u)
  return (
    <div className="space-y-4" data-testid="outcome-retro">
      {p.period && <p className="text-sm text-muted">{t('formats.retro.period', { period: p.period })}</p>}
      <div className="grid gap-4 lg:grid-cols-3">
        {COLUMNS.map(({ key, icon: Icon }) => {
          const themes: { label: string; items: string[]; supporters: string[] }[] = p.themes?.[key] ?? []
          return (
            <Panel key={key} className="min-w-0" data-testid={`retro-${key}`}>
              <PanelHeader title={<span className="flex items-center gap-2"><Icon aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t(`formats.retro.${key}`)}</span>} action={<span className="text-xs text-muted tabular-nums">{num(themes.length)}</span>} />
              {themes.length ? (
                <ul className="divide-y divide-border">
                  {themes.map((th, i) => (
                    <li key={i} className="px-3 py-2.5">
                      <p className="text-base font-medium text-fg">{th.label}</p>
                      <ul className="mt-1 space-y-0.5 text-sm text-muted">{th.items.map((x, j) => <li key={j}>{x}</li>)}</ul>
                      {th.supporters.length > 0 && <p className="mt-1 text-xs text-faint">{th.supporters.map(name).join(', ')}</p>}
                    </li>
                  ))}
                </ul>
              ) : <p className="px-3 py-3 text-sm text-muted">{t('formats.retro.empty')}</p>}
            </Panel>
          )
        })}
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- conversation prep: agenda */

function NotesForm({ ctx }: { ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const [notes, setNotes] = useState('')
  const [items, setItems] = useState<{ title: string; owner: string; due: string }[]>([])
  const save = useOutcomeMutation(() => api.recordNotes(ctx.extensyvId, notes.trim(), items.filter((i) => i.title.trim()).map((i): ActionItemInput => ({
    title: i.title.trim(), owner_id: i.owner || null, due_date: i.due ? new Date(`${i.due}T17:00:00`).toISOString() : null,
  }))), t('formats.agenda.saved'))
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (notes.trim()) save.mutate(undefined) }} data-testid="notes-form">
      <Field label={t('formats.agenda.notes')} hint={t('formats.agenda.notesHint')}>
        <Textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} data-testid="notes-text" />
      </Field>
      <div>
        <div className="text-sm font-medium text-fg">{t('formats.agenda.actionItems')}</div>
        <div className="mt-1.5 space-y-2">
          {items.map((it, i) => (
            <div key={i} className="grid gap-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_9rem_2rem]">
              <Input aria-label={t('formats.agenda.itemTitle', { n: i + 1 })} placeholder={t('formats.agenda.itemPlaceholder')} value={it.title} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))} />
              <Select aria-label={t('formats.agenda.itemOwner', { n: i + 1 })} value={it.owner} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, owner: e.target.value } : x)))}>
                <option value="">{t('actions.unassigned')}</option>
                {ctx.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
              <Input type="date" aria-label={t('formats.agenda.itemDue', { n: i + 1 })} value={it.due} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, due: e.target.value } : x)))} />
              <IconButton aria-label={t('common.remove')} onClick={() => setItems(items.filter((_, j) => j !== i))}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
            </div>
          ))}
        </div>
        <Button size="sm" variant="ghost" className="mt-1.5" onClick={() => setItems([...items, { title: '', owner: '', due: '' }])}><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('formats.agenda.addItem')}</Button>
      </div>
      <Button type="submit" variant="primary" disabled={!notes.trim()} loading={save.isPending} data-testid="notes-save">{t('formats.agenda.save')}</Button>
      <ErrorNote error={save.error} />
    </form>
  )
}

/** The live conversation Extensyv asked for, and whether a calendar slot was booked (ledger: live_meeting_*). */
export function LiveConversation({ ledger, nameOf, decisionId }: { ledger?: LedgerEvent[]; nameOf: (u: string) => string; decisionId?: string | null }) {
  const { t } = useTranslation()
  const events = (ledger ?? []).filter((e) => (decisionId === undefined || (e.decision_id ?? null) === (decisionId ?? null)))
  const req = [...events].reverse().find((e) => e.event_type === 'live_meeting_requested')
  if (!req) return null
  const booked = [...events].reverse().find((e) => e.event_type === 'live_meeting_booked' && e.seq > req.seq)
  const unbooked = [...events].reverse().find((e) => e.event_type === 'live_meeting_unbooked' && e.seq > req.seq)
  const p = req.payload
  return (
    <div className="flex gap-3 rounded-md border border-border bg-panel px-3 py-2.5" data-testid="live-recommendation" role="note">
      <MessageSquareQuote aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
      <div className="min-w-0 flex-1 text-sm">
        <p className="text-fg"><span className="font-medium">{t('formats.live.title', { minutes: p.suggested_minutes ?? 20 })}</span>{p.reason && <span className="text-muted"> · {p.reason}</span>}</p>
        {(p.attendee_ids ?? []).length > 0 && <p className="mt-0.5 text-muted">{(p.attendee_ids as string[]).map(nameOf).join(', ')}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-2">
          {booked ? (
            <>
              <Badge tone="success" icon={CalendarCheck} data-testid="live-booked">{t('formats.live.booked', { when: fullDate(booked.payload.start) })}</Badge>
              {booked.payload.url && <a className="text-sm text-fg underline" href={booked.payload.url} target="_blank" rel="noopener noreferrer">{t('formats.live.openEvent')}</a>}
            </>
          ) : unbooked ? <Badge tone="warning" icon={CalendarX}>{t('formats.live.unbooked')}</Badge>
            : <Badge icon={Hourglass}>{t('formats.live.notBooked')}</Badge>}
        </p>
      </div>
    </div>
  )
}

export function AgendaView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const agenda: { topic: string; minutes: number }[] = p.agenda ?? []
  const total = agenda.reduce((n, x) => n + (x.minutes || 0), 0)
  const notes: { entry_id: string; text: string; by: string; at: string; action_item_ids: string[] }[] = p.notes ?? []
  return (
    <div className="space-y-6" data-testid="outcome-agenda">
      <p className="text-md text-fg"><Badge dot={false} className="mr-2">{t(`formats.agenda.kinds.${p.kind === '1:1' ? 'one' : p.kind}`, { defaultValue: p.kind })}</Badge>{p.topic}</p>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,20rem)]">
        <Block title={t('formats.agenda.shared')} count={agenda.length}>
          <ol className="divide-y divide-border rounded-lg border border-border">
            {agenda.map((a, i) => (
              <li key={i} className="flex items-center gap-3 px-4 py-2.5">
                <span className="w-5 text-right text-sm text-muted tabular-nums">{i + 1}</span>
                <span className="min-w-0 flex-1 text-base text-fg">{a.topic}</span>
                <span className="text-sm text-muted tabular-nums">{t('formats.agenda.min', { count: a.minutes })}</span>
              </li>
            ))}
            <li className="flex justify-between px-4 py-2 text-sm text-muted"><span>{t('formats.agenda.total')}</span><span className="tabular-nums">{t('formats.agenda.min', { count: total })}</span></li>
          </ol>
          <p className="mt-2 text-xs text-muted">{t('formats.agenda.private')}</p>
        </Block>
        <div className="space-y-4">
          <Block title={t('formats.agenda.suggested')}>
            <p className="text-base text-fg">{t('formats.agenda.suggestedBody', { minutes: p.suggested_minutes ?? 20, names: (p.attendee_ids ?? []).map(ctx.nameOf).join(', ') })}</p>
            <div className="mt-2"><LiveConversation ledger={ctx.ledger} nameOf={ctx.nameOf} /></div>
          </Block>
          {(p.ground_rules ?? []).length > 0 && <Block title={t('formats.agenda.groundRules')}><Bullets items={p.ground_rules} empty="" /></Block>}
        </div>
      </div>
      <Block title={t('formats.agenda.afterwards')} count={notes.length}>
        {notes.length > 0 && (
          <ul className="mb-4 space-y-2">
            {notes.map((n) => (
              <li key={n.entry_id} className="rounded-md border border-border bg-panel px-3 py-2.5 text-sm">
                <p className="text-xs text-muted">{ctx.nameOf(n.by)} · {day(n.at)} · {t('formats.agenda.itemsCreated', { count: n.action_item_ids.length })}</p>
                <p className="mt-1 whitespace-pre-wrap text-base text-fg">{n.text}</p>
              </li>
            ))}
          </ul>
        )}
        {ctx.isOwner ? <NotesForm ctx={ctx} /> : notes.length === 0 && <p className="text-sm text-muted">{t('formats.agenda.ownerRecords')}</p>}
      </Block>
    </div>
  )
}

/* ---------------------------------------------------------------- the dispatcher */

/* ---------------------------------------------------------------- learning */
interface LearnRow { user_id: string; name: string; status: string; modules_done: string[]; best_percent: number | null; attempts_used: number }
export function LearningView({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const p = o.payload
  const qa: QA[] = p.qa ?? []
  const course = p.course as { id: string; status: string; title: string; pass_percent: number; has_quiz: boolean; questions: number; suggested: number; modules: number; learners: number } | null
  const progress = p.progress as { learners: number; passed: number; failed: number; expired: number; awaiting_grade: number; resolved: number; average_percent: number | null; pass_rate: number | null } | null
  const roster: LearnRow[] = p.roster ?? []
  return (
    <div className="space-y-6" data-testid="outcome-learning">
      <Notice tone={p.finished ? 'success' : 'warning'}>
        {!course ? t('formats.learning.noCourse') : course.status === 'draft' ? t('formats.learning.draft', { questions: course.questions, suggested: course.suggested })
          : p.finished ? t('formats.learning.finished') : t('formats.learning.running', { done: progress?.resolved ?? 0, total: progress?.learners ?? 0 })}
      </Notice>
      {course && (
        <Block title={t('formats.learning.course')}>
          <p className="text-base text-fg">{course.title} <Badge dot={false}>{t(`followups.course.status.${course.status}`)}</Badge></p>
          <p className="mt-1 text-sm text-muted">{t('formats.learning.shape', { modules: course.modules, questions: course.questions, percent: course.pass_percent, learners: course.learners })}</p>
          <Link className="mt-2 inline-flex items-center gap-1 text-sm font-medium text-fg underline underline-offset-2" to={`/extensyvs/${ctx.extensyvId}/followups`} data-testid="open-course">{t('formats.learning.open')}<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></Link>
        </Block>
      )}
      {progress && (
        <Block title={t('formats.learning.results')}>
          <p className="text-sm text-muted tabular-nums" data-testid="learning-progress">
            {t('formats.learning.summary', { passed: progress.passed, failed: progress.failed, expired: progress.expired, awaiting: progress.awaiting_grade })}
            {progress.average_percent != null && ` · ${t('followups.course.average', { percent: num(progress.average_percent, { maximumFractionDigits: 1 }) })}`}
          </p>
          <ul className="mt-2 divide-y divide-border rounded-lg border border-border">
            {roster.map((r) => (
              <li key={r.user_id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
                <Avatar name={r.name} size="sm" /><span className="flex-1 text-fg">{r.name}</span>
                {r.best_percent != null && <span className="text-muted tabular-nums">{num(r.best_percent, { maximumFractionDigits: 1 })}%</span>}
                <Badge tone={r.status === 'passed' ? 'success' : r.status === 'failed' ? 'danger' : r.status === 'expired' ? 'warning' : 'neutral'}>{t(`followups.course.enrollment.${r.status}`)}</Badge>
              </li>
            ))}
          </ul>
        </Block>
      )}
      <Block title={t('formats.alignment.qa')} count={qa.length}>
        {qa.length ? (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {qa.map((q) => (
              <li key={q.question_id} className="px-4 py-3" data-testid="qa-item">
                <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
                  <Badge tone={q.type === 'concern' ? 'warning' : 'info'} icon={q.type === 'concern' ? CircleAlert : CircleHelp}>{t(`formats.alignment.${q.type}`)}</Badge>
                  <span className="inline-flex items-center gap-1.5"><Avatar name={q.raised_by_name} agent userId={q.raised_by} size="xs" />{t('formats.alignment.agentOf', { name: q.raised_by_name })}</span>
                </p>
                <p className="mt-1.5 text-base text-fg">{q.text}</p>
                {q.answer
                  ? <p className="mt-2 rounded-md bg-subtle px-3 py-2 text-base text-fg"><span className="text-muted">{t('formats.alignment.ownerAnswered')} </span>{q.answer}</p>
                  : ctx.isOwner && ctx.open ? <AnswerForm q={q} ctx={ctx} /> : <p className="mt-1.5 text-sm text-muted">{t('formats.alignment.awaitingAnswer')}</p>}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-muted">{t('formats.learning.noQuestions')}</p>}
      </Block>
    </div>
  )
}
const VIEWS = { shortlist: ShortlistView, digest: DigestView, ranking: RankingView, alignment: AlignmentView, retro: RetroView, agenda: AgendaView, learning: LearningView }

/** Renders an outcome by its kind. */
export function OutcomeBody({ o, ctx }: { o: Outcome; ctx: OutcomeCtx }) {
  const { t } = useTranslation()
  const View = VIEWS[o.kind]
  if (!View) return <EmptyState compact title={t('formats.unknownKind', { kind: o.kind })} />
  return <View o={o} ctx={ctx} />
}
