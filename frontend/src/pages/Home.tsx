import { useState, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowRight, CalendarClock, CircleCheck, FileSignature, ListTodo, MessageCircleQuestionMark, Plus, Star, type LucideIcon,
} from 'lucide-react'
import { api, canCreateRole, useMe } from '../api/client'
import {
  useMeenoes, useMyActionItems, usePendingCards, usePendingCheckins, useTimeReturned, useTrustMe, useTrustPending,
} from '../api/queries'
import {
  AvatarStack, Badge, Button, ButtonLink, DataTable, EmptyState, ErrorState, Input, PageHeader, Panel, PanelHeader, Progress,
  RelTime, Sep, SkeletonList, Stat, cn, useToast, type Column,
} from '../components/ui'
import { Tooltip } from '../components/ui/overlay'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { MEENOE_STATUS_LABEL, formatLabel, fullDate, meenoeTone, num, plural } from '../lib/format'
import { decidedCount, nextStep, whenLabel } from '../lib/meenoe'
import type { ActionItem, CheckIn, Meenoe, PendingRating } from '../types'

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

function CheckinRow({ c, meenoeTitle }: { c: CheckIn; meenoeTitle?: string }) {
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
    onSuccess: () => toast('Answer sent to your agent.', 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['checkins'] }),
  })
  const opts = c.options?.filter(Boolean) ?? []
  return (
    <WorkRow
      icon={MessageCircleQuestionMark} kind="Your agent asks" urgent testid="work-checkin"
      title={<><span className="font-medium">Your agent asks:</span> {c.question}</>}
      from={<>{c.decision_title ?? 'A decision'}{meenoeTitle ? ` · ${meenoeTitle}` : ''}</>}
      when={c.expires_at ? <RelTime iso={c.expires_at} prefix="expires " /> : <RelTime iso={c.asked_at} />}
    >
      <form
        className="mt-2 flex flex-wrap items-center gap-2"
        onSubmit={(e) => { e.preventDefault(); if (text.trim()) answer.mutate(text.trim()) }}
      >
        {opts.map((o) => (
          <Button key={o} size="sm" disabled={answer.isPending} onClick={() => answer.mutate(o)}>
            {o}{c.default_answer === o && <span className="text-xs text-muted">default</span>}
          </Button>
        ))}
        <label className="sr-only" htmlFor={`ci-${c.id}`}>Answer in your own words</label>
        <Input id={`ci-${c.id}`} value={text} onChange={(e) => setText(e.target.value)} placeholder={opts.length ? 'Or answer in your own words' : 'Your answer'} className="h-7 max-w-xs flex-1 text-sm" />
        <Button size="sm" variant="primary" type="submit" disabled={!text.trim()} loading={answer.isPending}>Send</Button>
      </form>
      {c.default_answer && <p className="mt-1.5 text-xs text-muted">If you do not answer, it proceeds with “{c.default_answer}”.</p>}
    </WorkRow>
  )
}

function RatingRow({ r }: { r: PendingRating }) {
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
    onSuccess: () => toast('Thanks. Your rating trains how much to trust your agent.', 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['trust'] }),
  })
  return (
    <WorkRow
      icon={Star} kind="Rate your agent" testid="work-rating"
      title={<>{r.question} <span className="text-muted">— {r.decision_title}</span></>}
      from={r.meenoe_title}
      when={r.requested_at ? <RelTime iso={r.requested_at} /> : undefined}
      action={
        <div role="group" aria-label={`Rate 1 to 5: ${r.decision_title}`} className="flex rounded-md border border-border-strong bg-panel shadow-panel">
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n} type="button" disabled={rate.isPending} onClick={() => rate.mutate(n)} aria-label={`${n} of 5`}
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
    onSuccess: () => toast(`Done: ${a.title}`, 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['action-items'] }),
  })
  const overdue = !!a.due_date && new Date(a.due_date).getTime() < Date.now()
  return (
    <WorkRow
      icon={ListTodo} kind="Action item" urgent={overdue} testid="work-action"
      title={a.title}
      from={a.meenoe_title ?? 'Action item'}
      when={a.due_date ? <span className={cn(overdue && 'font-medium text-fg')}>{overdue ? 'Overdue · ' : 'Due '}<RelTime iso={a.due_date} /></span> : 'No due date'}
      action={<Button size="sm" loading={done.isPending} onClick={() => done.mutate()}><CircleCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />Mark done</Button>}
    />
  )
}

/* ---------------------------------------------------------------- page */

const WEEK = 7 * 86_400_000

export default function Home() {
  const me = useMe().data!
  const nav = useNavigate()
  const meenoes = useMeenoes()
  const cards = usePendingCards()
  const checkins = usePendingCheckins()
  const actions = useMyActionItems('open')
  const ratings = useTrustPending()
  const trust = useTrustMe()
  const time = useTimeReturned()
  useBreadcrumbs([{ label: 'Home' }])

  const userId = me.user.id
  const list = meenoes.data ?? []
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
  const loading = meenoes.isPending || cards.isPending
  const active = list.filter((m) => m.status !== 'closed')
  const decided = list.reduce((n, m) => n + decidedCount(m), 0)

  const verdict = loading ? 'Your work' : count === 0 ? 'Nothing needs you' : count === 1 ? '1 thing needs you' : `${num(count)} things need you`

  const columns: Column<Meenoe>[] = [
    {
      id: 'title', header: 'Meenoe', sort: (m) => m.title,
      cell: (m) => (
        <div className="min-w-0">
          <Link to={`/meenoes/${m.id}`} className="block truncate font-medium text-fg hover:underline">{m.title}</Link>
          <span className="block truncate text-sm text-muted">{formatLabel(m.format)}</span>
        </div>
      ),
    },
    { id: 'status', header: 'Status', width: '7.5rem', cell: (m) => <Badge tone={meenoeTone[m.status]}>{MEENOE_STATUS_LABEL[m.status]}</Badge> },
    { id: 'progress', header: 'Decisions', width: '9rem', hideBelow: 'md', cell: (m) => <Progress value={decidedCount(m)} total={m.decision_summaries.length} /> },
    {
      id: 'next', header: 'Next step for you', width: '13rem', hideBelow: 'sm',
      cell: (m) => {
        const s = nextStep(m, userId, pendingCards)
        return <span className={cn('flex items-center gap-1.5 text-sm', s.needsMe ? 'font-medium text-fg' : 'text-muted')}>
          {s.needsMe && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-warning" />}{s.text}
        </span>
      },
    },
    { id: 'people', header: 'People', width: '7rem', hideBelow: 'lg', cell: (m) => <AvatarStack people={m.participants.map((p) => ({ id: p.user_id, name: p.name }))} /> },
    { id: 'start', header: 'When', width: '8rem', align: 'right', sort: (m) => m.start_time, hideBelow: 'md', cell: (m) => <Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time} className="whitespace-nowrap text-sm text-muted">{whenLabel(m).text}</time></Tooltip> },
  ]

  return (
    <div className="space-y-6">
      <PageHeader
        title={verdict} titleTestId="home-verdict"
        meta={<><span>{me.org.name}</span><Sep /><span>{new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}</span></>}
      />

      <Panel aria-labelledby="needs-you">
        <PanelHeader id="needs-you" title="Needs you" action={count > 0 && <span className="text-sm text-muted tabular-nums">{plural(count, 'item')}</span>} />
        {loading && <SkeletonList rows={3} />}
        {!loading && meenoes.error && <ErrorState error={meenoes.error} onRetry={() => meenoes.refetch()} />}
        {!loading && !meenoes.error && count === 0 && (
          <EmptyState
            compact icon={CircleCheck} title="You are clear"
            action={<ButtonLink to="/meenoes" size="sm">Browse Meenoes</ButtonLink>}
          >
            Your agents are handling everything; you are asked only when a decision needs you.
          </EmptyState>
        )}
        {!loading && count > 0 && (
          <ul className="divide-y divide-border" data-testid="needs-you">
            {openCheckins.map((c) => <CheckinRow key={c.id} c={c} meenoeTitle={titleOf(c.meenoe_id)} />)}
            {pendingCards.map((c) => (
              <WorkRow
                key={c.id} icon={FileSignature} kind="Decision card" urgent testid="work-card"
                title={<><span className="font-medium">Decide:</span> {c.decision_title}</>}
                from={<>{c.meenoe_title}{c.card_type === 'disagreement' && ' · the agents disagree'}</>}
                when={<RelTime iso={c.shown_at} />}
                action={<ButtonLink size="sm" variant="primary" to={`/inbox?item=card-${c.id}`}>Review card</ButtonLink>}
              />
            ))}
            {unlocked.map((m) => {
              const p = m.participants.find((x) => x.user_id === userId)!
              return (
                <WorkRow
                  key={m.id} icon={CalendarClock} kind="Mandate" testid="work-mandate"
                  title={<><span className="font-medium">{p.configured ? 'Lock your mandate' : 'Write your mandate'}</span> for {m.title}</>}
                  from={`${m.participants.filter((x) => x.locked).length} of ${m.participants.length} locked`}
                  when={<RelTime iso={m.start_time} prefix="locks " />}
                  action={<ButtonLink size="sm" to={`/meenoes/${m.id}/mandate`}>{p.configured ? 'Review and lock' : 'Write mandate'}</ButtonLink>}
                />
              )
            })}
            {dueActions.map((a) => <ActionRow key={a.id} a={a} />)}
            {toRate.map((r) => <RatingRow key={r.decision_id} r={r} />)}
          </ul>
        )}
      </Panel>

      <Panel className="grid grid-cols-2 gap-px overflow-hidden bg-border lg:grid-cols-4 [&>*]:bg-panel" aria-label="This month">
        <Stat
          label="Time returned this month" testid="stat-hours"
          value={time ? num(time.thisMonth, { maximumFractionDigits: 1 }) : '—'} unit={time ? 'h' : undefined}
          delta={time ? (time.lastMonth == null ? null : Math.round((time.thisMonth - time.lastMonth) * 10) / 10) : undefined}
          deltaLabel="h vs last month" hint={time ? undefined : 'Not reported on this server'}
        />
        <Stat label="Decisions closed" value={num(decided)} hint={`across ${plural(list.length, 'Meenoe')}`} testid="stat-decided" />
        <Stat
          label="Your agent's representation" testid="stat-trust"
          value={trust.data?.average_score != null ? num(trust.data.average_score, { maximumFractionDigits: 1 }) : '—'}
          unit={trust.data?.average_score != null ? '/ 5' : undefined}
          hint={trust.data ? `${plural(trust.data.ratings_count, 'rating')}${trust.data.alignment_rate != null ? ` · ${Math.round(trust.data.alignment_rate * 100)}% aligned` : ''}` : 'No ratings yet'}
        />
        <Stat label="Active Meenoes" value={num(active.length)} hint={`${num(active.filter((m) => m.status === 'running').length)} running now`} testid="stat-active" />
      </Panel>

      <section aria-labelledby="active-meenoes">
        <div className="mb-2 flex items-center justify-between">
          <h2 id="active-meenoes" className="text-base font-semibold text-fg">Active Meenoes</h2>
          <Link to="/meenoes" className="inline-flex items-center gap-1 text-sm text-muted hover:text-fg">All Meenoes<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></Link>
        </div>
        <Panel>
          <DataTable
            caption="Active Meenoes" columns={columns} rows={meenoes.data ? active.slice(0, 8) : undefined}
            rowKey={(m) => m.id} rowTestId="meenoe-item" onOpen={(m) => nav(`/meenoes/${m.id}`)}
            loading={meenoes.isPending} error={meenoes.error} onRetry={() => meenoes.refetch()}
            empty={
              <EmptyState
                compact icon={Plus} title="No active Meenoes"
                action={canCreateRole(me.membership.role) && <ButtonLink to="/meenoes/new" variant="primary" size="sm">New Meenoe</ButtonLink>}
              >
                Start one for a decision you would otherwise call a meeting for.
              </EmptyState>
            }
          />
        </Panel>
      </section>
    </div>
  )
}
