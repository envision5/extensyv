import { useState, type ReactNode } from 'react'
import { locale } from '../i18n'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight, CalendarClock, CircleCheck, FileSignature, ListTodo, MessageCircleQuestionMark, Plus, Star, type LucideIcon,
} from 'lucide-react'
import { api, canCreateRole, useMe } from '../api/client'
import {
  useExtensyvs, useMyActionItems, usePendingCards, usePendingCheckins, useTimeReturned, useTrustMe, useTrustPending,
} from '../api/queries'
import {
  AvatarStack, Badge, Button, ButtonLink, DataTable, EmptyState, ErrorState, Input, PageHeader, Panel, PanelHeader, Progress,
  RelTime, Sep, SkeletonList, Stat, cn, useToast, type Column,
} from '../components/ui'
import { Tooltip } from '../components/ui/overlay'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { EXTENSYV_STATUS_LABEL, formatLabel, fullDate, extensyvTone, num, pct } from '../lib/format'
import { decidedCount, nextStep, whenLabel } from '../lib/extensyv'
import type { ActionItem, CheckIn, Extensyv, PendingRating } from '../types'
import CalendarSuggestions from '../components/CalendarSuggestions'
import { useTranslation } from 'react-i18next'

/* ---------------------------------------------------------------- one row of "needs you" */

function WorkRow({ icon: Icon, kind, title, from, when, action, children, urgent, testid }: {
  icon: LucideIcon; kind: string; title: ReactNode; from: ReactNode; when?: ReactNode; action?: ReactNode; children?: ReactNode
  urgent?: boolean; testid?: string
}) {
  return (
    <li className="px-4 py-3" data-testid={testid}>
      <div className="flex flex-wrap items-start gap-3 sm:flex-nowrap">
        <span aria-hidden className={cn('mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border', urgent ? 'border-warning/40 bg-warning-subtle text-warning' : 'border-border bg-subtle text-muted')}>
          <Icon className="h-4 w-4" strokeWidth={1.5} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-base text-fg"><span className="sr-only">{kind}: </span>{title}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-sm text-muted">
            <span className="truncate">{from}</span>
            {when && <><Sep />{when}</>}
          </p>
          {children}
        </div>
        {action && <div className="shrink-0 max-sm:basis-full max-sm:pl-10">{action}</div>}
      </div>
    </li>
  )
}

function CheckinRow({ c, extensyvTitle }: { c: CheckIn; extensyvTitle?: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [text, setText] = useState('')
  const answer = useMutation({
    mutationFn: (a: string) => api.answerCheckin(c.id, a),
    // optimistic: the question leaves the list at once and comes back if the answer fails
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: ['checkins', 'pending'] })
      const prev = qc.getQueryData<CheckIn[]>(['checkins', 'pending'])
      qc.setQueryData<CheckIn[]>(['checkins', 'pending'], (xs) => xs?.filter((x) => x.id !== c.id))
      return { prev }
    },
    onError: (e, _, ctx) => { qc.setQueryData(['checkins', 'pending'], ctx?.prev); toast((e as Error).message, 'danger') },
    onSuccess: () => toast(t('home.work.answerSent'), 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['checkins'] }),
  })
  const opts = c.options?.filter(Boolean) ?? []
  return (
    <WorkRow
      icon={MessageCircleQuestionMark} kind={t('home.work.agentAsks')} urgent testid="work-checkin"
      title={<><span className="font-medium">{t('home.work.agentAsks')}:</span> {c.question}</>}
      from={<>{c.decision_title ?? t('home.work.aDecision')}{extensyvTitle ? ` · ${extensyvTitle}` : ''}</>}
      when={c.expires_at ? <RelTime iso={c.expires_at} prefix={t('home.work.expires')} /> : <RelTime iso={c.asked_at} />}
    >
      <form
        className="mt-2 flex flex-wrap items-center gap-2"
        onSubmit={(e) => { e.preventDefault(); if (text.trim()) answer.mutate(text.trim()) }}
      >
        {opts.map((o) => (
          <Button key={o} size="sm" disabled={answer.isPending} onClick={() => answer.mutate(o)}>
            {o}{c.default_answer === o && <span className="text-xs text-muted">{t('home.work.defaultTag')}</span>}
          </Button>
        ))}
        <label className="sr-only" htmlFor={`ci-${c.id}`}>{t('home.work.ownWords')}</label>
        <Input id={`ci-${c.id}`} value={text} onChange={(e) => setText(e.target.value)} placeholder={opts.length ? t('home.work.orOwnWords') : t('home.work.yourAnswer')} className="h-7 max-w-xs flex-1 text-sm" />
        <Button size="sm" variant="primary" type="submit" disabled={!text.trim()} loading={answer.isPending}>{t('home.work.send')}</Button>
      </form>
      {c.default_answer && <p className="mt-1.5 text-xs text-muted">{t('home.work.proceedsWith', { answer: c.default_answer })}</p>}
    </WorkRow>
  )
}

function RatingRow({ r }: { r: PendingRating }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const rate = useMutation({
    mutationFn: (score: number) => api.rate(r.decision_id, score),
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: ['trust', 'pending'] })
      const prev = qc.getQueryData(['trust', 'pending'])
      qc.setQueryData<{ ratings: PendingRating[] }>(['trust', 'pending'], (d) => d && { ...d, ratings: d.ratings.filter((x) => x.decision_id !== r.decision_id) })
      return { prev }
    },
    onError: (e, _, ctx) => { qc.setQueryData(['trust', 'pending'], ctx?.prev); toast((e as Error).message, 'danger') },
    onSuccess: () => toast(t('home.work.rated'), 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['trust'] }),
  })
  return (
    <WorkRow
      icon={Star} kind={t('home.work.rate')} testid="work-rating"
      title={<>{r.question} <span className="text-muted">— {r.decision_title}</span></>}
      from={r.extensyv_title}
      when={r.requested_at ? <RelTime iso={r.requested_at} /> : undefined}
      action={
        <div role="group" aria-label={t('home.work.rateAria', { title: r.decision_title })} className="flex rounded-md border border-border-strong bg-panel shadow-panel">
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n} type="button" disabled={rate.isPending} onClick={() => rate.mutate(n)} aria-label={t('home.work.rateN', { n })}
              className="h-7 w-7 border-l border-border text-sm text-muted tabular-nums first:rounded-l-md first:border-l-0 last:rounded-r-md hover:bg-hover hover:text-fg pointer-coarse:h-11 pointer-coarse:w-10"
            >
              {n}
            </button>
          ))}
        </div>
      }
    />
  )
}

function ActionRow({ a }: { a: ActionItem }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const done = useMutation({
    mutationFn: () => api.updateActionItem(a.id, { status: 'done' }),
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: ['action-items'] })
      const prev = qc.getQueryData<ActionItem[]>(['action-items', 'mine', 'open'])
      qc.setQueryData<ActionItem[]>(['action-items', 'mine', 'open'], (xs) => xs?.filter((x) => x.id !== a.id))
      return { prev }
    },
    onError: (e, _, ctx) => { qc.setQueryData(['action-items', 'mine', 'open'], ctx?.prev); toast((e as Error).message, 'danger') },
    onSuccess: () => toast(t('home.work.done', { title: a.title }), 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['action-items'] }),
  })
  const overdue = !!a.due_date && new Date(a.due_date).getTime() < Date.now()
  return (
    <WorkRow
      icon={ListTodo} kind={t('home.work.action')} urgent={overdue} testid="work-action"
      title={a.title}
      from={a.extensyv_title ?? t('home.work.action')}
      when={a.due_date ? <span className={cn(overdue && 'font-medium text-fg')}>{overdue ? t('home.work.overdue') : t('home.work.due')}<RelTime iso={a.due_date} /></span> : t('home.work.noDue')}
      action={<Button size="sm" loading={done.isPending} onClick={() => done.mutate()}><CircleCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('home.work.markDone')}</Button>}
    />
  )
}

/* ---------------------------------------------------------------- page */

const WEEK = 7 * 86_400_000

export default function Home() {
  const { t } = useTranslation()
  const me = useMe().data!
  const nav = useNavigate()
  const extensyvs = useExtensyvs()
  const cards = usePendingCards()
  const checkins = usePendingCheckins()
  const actions = useMyActionItems('open')
  const ratings = useTrustPending()
  const trust = useTrustMe()
  const time = useTimeReturned()
  useBreadcrumbs([{ label: t('nav.home') }])

  const userId = me.user.id
  const list = extensyvs.data ?? []
  const titleOf = (id: string) => list.find((m) => m.id === id)?.title
  const openCheckins = (checkins.data ?? []).filter((c) => c.status === 'pending' || c.status === 'defaulted')
  const unlocked = list.filter((m) => {
    const p = m.participants.find((x) => x.user_id === userId)
    return m.status === 'setup' && p && !p.locked && p.authority_level !== 'informed'
  })
  const dueActions = (actions.data ?? []).filter((a) => !a.proposed && a.due_date && new Date(a.due_date).getTime() < Date.now() + WEEK)
  const toRate = ratings.data?.ratings ?? []
  const pendingCards = cards.data ?? []
  const count = openCheckins.length + pendingCards.length + unlocked.length + dueActions.length + toRate.length
  const loading = extensyvs.isPending || cards.isPending
  const active = list.filter((m) => m.status !== 'closed')
  const decided = list.reduce((n, m) => n + decidedCount(m), 0)

  const verdict = loading ? t('home.yourWork') : count === 0 ? t('home.nothing') : t('home.needs', { count })

  const columns: Column<Extensyv>[] = [
    {
      id: 'title', header: t('home.col.extensyv'), sort: (m) => m.title,
      cell: (m) => (
        <div className="min-w-0">
          <Link to={`/extensyvs/${m.id}`} className="block truncate font-medium text-fg hover:underline">{m.title}</Link>
          <span className="block truncate text-sm text-muted">{formatLabel(m.format)}</span>
        </div>
      ),
    },
    { id: 'status', header: t('home.col.status'), width: '7.5rem', cell: (m) => <Badge tone={extensyvTone[m.status]}>{EXTENSYV_STATUS_LABEL[m.status]}</Badge> },
    { id: 'progress', header: t('home.col.decisions'), width: '9rem', hideBelow: 'md', cell: (m) => <Progress value={decidedCount(m)} total={m.decision_summaries.length} /> },
    {
      id: 'next', header: t('home.col.next'), width: '13rem', hideBelow: 'sm',
      cell: (m) => {
        const s = nextStep(m, userId, pendingCards)
        return <span className={cn('flex items-center gap-1.5 text-sm', s.needsMe ? 'font-medium text-fg' : 'text-muted')}>
          {s.needsMe && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-warning" />}{s.text}
        </span>
      },
    },
    { id: 'people', header: t('home.col.people'), width: '7rem', hideBelow: 'lg', cell: (m) => <AvatarStack people={m.participants.map((p) => ({ id: p.user_id, name: p.name }))} /> },
    { id: 'start', header: t('home.col.when'), width: '8rem', align: 'right', sort: (m) => m.start_time, hideBelow: 'md', cell: (m) => <Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time} className="whitespace-nowrap text-sm text-muted">{whenLabel(m).text}</time></Tooltip> },
  ]

  return (
    <div className="space-y-6">
      <PageHeader
        title={verdict} titleTestId="home-verdict"
        meta={<><span>{me.org.name}</span><Sep /><span>{new Date().toLocaleDateString(locale(), { weekday: 'long', month: 'long', day: 'numeric' })}</span></>}
      />

      <Panel aria-labelledby="needs-you">
        <PanelHeader id="needs-you" title={t('home.needsYou')} action={count > 0 && <span className="text-sm text-muted tabular-nums">{t('home.items', { count })}</span>} />
        {loading && <SkeletonList rows={3} />}
        {!loading && extensyvs.error && <ErrorState error={extensyvs.error} onRetry={() => extensyvs.refetch()} />}
        {!loading && !extensyvs.error && count === 0 && (
          <EmptyState
            compact ghost title={t('home.clear')}
            action={<ButtonLink to="/extensyvs" size="sm">{t('home.browse')}</ButtonLink>}
          >
            {t('home.clearBody')}
          </EmptyState>
        )}
        {!loading && count > 0 && (
          <ul className="divide-y divide-border" data-testid="needs-you">
            {openCheckins.map((c) => <CheckinRow key={c.id} c={c} extensyvTitle={titleOf(c.extensyv_id)} />)}
            {pendingCards.map((c) => (
              <WorkRow
                key={c.id} icon={FileSignature} kind={t('home.work.card')} urgent testid="work-card"
                title={<><span className="font-medium">{t('home.work.decide')}</span> {c.decision_title}</>}
                from={<>{c.extensyv_title}{c.card_type === 'disagreement' && t('home.work.disagree')}</>}
                when={<RelTime iso={c.shown_at} />}
                action={<ButtonLink size="sm" variant="primary" to={`/inbox?item=card-${c.id}`}>{t('home.work.reviewCard')}</ButtonLink>}
              />
            ))}
            {unlocked.map((m) => {
              const p = m.participants.find((x) => x.user_id === userId)!
              return (
                <WorkRow
                  key={m.id} icon={CalendarClock} kind={t('home.work.mandate')} testid="work-mandate"
                  title={<><span className="font-medium">{p.configured ? t('home.work.lockMandate') : t('home.work.writeMandate')}</span> {t('home.work.forTitle', { title: m.title })}</>}
                  from={t('home.work.lockedOf', { locked: m.participants.filter((x) => x.locked).length, total: m.participants.length })}
                  when={<RelTime iso={m.start_time} prefix={t('home.work.locks')} />}
                  action={<ButtonLink size="sm" to={`/extensyvs/${m.id}/mandate`}>{p.configured ? t('home.work.reviewLock') : t('home.work.writeMandateBtn')}</ButtonLink>}
                />
              )
            })}
            {dueActions.map((a) => <ActionRow key={a.id} a={a} />)}
            {toRate.map((r) => <RatingRow key={r.decision_id} r={r} />)}
          </ul>
        )}
      </Panel>

      {canCreateRole(me.membership.role) && <CalendarSuggestions />}

      <Panel className="grid grid-cols-2 gap-px overflow-hidden bg-border lg:grid-cols-4 [&>*]:bg-panel" aria-label={t('home.thisMonth')}>
        <Stat
          label={t('home.stat.hours')} testid="stat-hours"
          value={time ? num(time.thisMonth, { maximumFractionDigits: 1 }) : '—'} unit={time ? 'h' : undefined}
          delta={time ? (time.lastMonth == null ? null : Math.round((time.thisMonth - time.lastMonth) * 10) / 10) : undefined}
          deltaLabel={t('home.stat.hoursDelta')} hint={time ? undefined : t('home.stat.notReported')}
        />
        <Stat label={t('home.stat.decided')} value={num(decided)} hint={t('home.stat.across', { count: list.length })} testid="stat-decided" />
        <Stat
          label={t('home.stat.trust')} testid="stat-trust"
          value={trust.data?.average_score != null ? num(trust.data.average_score, { maximumFractionDigits: 1 }) : '—'}
          unit={trust.data?.average_score != null ? '/ 5' : undefined}
          hint={trust.data ? `${t('home.stat.ratings', { count: trust.data.ratings_count })}${trust.data.alignment_rate != null ? ` · ${t('home.stat.aligned', { pct: pct(trust.data.alignment_rate) })}` : ''}` : t('home.stat.noRatings')}
        />
        <Stat label={t('home.stat.active')} value={num(active.length)} hint={t('home.stat.running', { count: active.filter((m) => m.status === 'running').length })} testid="stat-active" />
      </Panel>

      <section aria-labelledby="active-extensyvs">
        <div className="mb-2 flex items-center justify-between">
          <h2 id="active-extensyvs" className="text-base font-semibold text-fg">{t('home.active')}</h2>
          <Link to="/extensyvs" className="inline-flex items-center gap-1 text-sm text-muted hover:text-fg">{t('home.all')}<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></Link>
        </div>
        <Panel>
          <DataTable
            caption={t('home.stat.active')} columns={columns} rows={extensyvs.data ? active.slice(0, 8) : undefined}
            rowKey={(m) => m.id} rowTestId="extensyv-item" onOpen={(m) => nav(`/extensyvs/${m.id}`)}
            loading={extensyvs.isPending} error={extensyvs.error} onRetry={() => extensyvs.refetch()}
            empty={
              <EmptyState
                compact icon={Plus} title={t('home.noActive')}
                action={canCreateRole(me.membership.role) && <ButtonLink to="/extensyvs/new" variant="primary" size="sm">{t('shell.newExtensyv')}</ButtonLink>}
              >
                {t('home.noActiveBody')}
              </EmptyState>
            }
          />
        </Panel>
      </section>
    </div>
  )
}
