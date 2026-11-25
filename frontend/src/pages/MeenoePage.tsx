import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom'
import { Copy, Download, Ellipsis, LayoutList, Lock, Play, ScrollText, Scale, SquarePen, Users } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { usePendingCards } from '../api/queries'
import {
  Avatar, Badge, Button, ButtonLink, DataTable, EmptyState, ErrorNote, ErrorState, LinkTabs, Menu, MenuContent, MenuItem,
  MenuSeparator, MenuTrigger, Notice, PageHeader, Panel, PanelHeader, RelTime, Select, Sep, Skeleton, SkeletonGroup, cn, useToast,
  type Column,
} from '../components/ui'
import { Tooltip } from '../components/ui/overlay'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { MEENOE_STATUS_LABEL, decisionState, formatLabel, fullDate, meenoeTone, num, plural } from '../lib/format'
import { decidedCount, nextStep, whenLabel } from '../lib/meenoe'
import type { Authority, DecisionSummary, Meenoe, Participant } from '../types'

export function useMeenoe(id: string) {
  const poll = usePollWhenOffline()
  return useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id), refetchInterval: poll, enabled: !!id })
}

const CONSTRAINT_KIND: Record<string, string> = {
  max_amount: 'Amount cap', max_term_months: 'Term cap', approval_above: 'Approval', required_signoff: 'Sign-off',
}
const AUTHORITY: Record<Authority, string> = { decider: 'Decider', consulted: 'Consulted', informed: 'Informed' }

function HeaderSkeleton() {
  return (
    <SkeletonGroup className="mb-6 space-y-2" label="Loading the Meenoe">
      <Skeleton className="h-7 w-72" />
      <Skeleton className="h-4 w-96 max-w-full" />
      <Skeleton className="mt-5 h-8 w-64" />
    </SkeletonGroup>
  )
}

/** The Meenoe header and its tabs (Overview, Room, Ledger: routes, so each is a link); the tab renders below. */
export default function MeenoeLayout() {
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const toast = useToast()
  const loc = useLocation()
  const { data: m, error, refetch } = useMeenoe(id)
  const tab = loc.pathname.endsWith('/room') ? 'Room' : loc.pathname.endsWith('/ledger') ? 'Ledger' : null
  useBreadcrumbs([{ label: 'Meenoes', to: '/meenoes' }, { label: m?.title ?? 'Meenoe', to: tab ? `/meenoes/${id}` : undefined }, ...(tab ? [{ label: tab }] : [])])
  const refresh = () => { qc.invalidateQueries({ queryKey: ['meenoe', id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) }
  const lockAll = useMutation({ mutationFn: () => api.lockAll(id), onSuccess: () => { refresh(); toast('All mandates are locked.', 'success') } })
  const start = useMutation({ mutationFn: () => api.start(id), onSuccess: () => { refresh(); toast('Started. The agents are deliberating.', 'success') } })
  if (error) return <ErrorState error={error} title="This Meenoe did not load" onRetry={() => refetch()} />
  if (!m) return <HeaderSkeleton />
  const isOwner = m.owner_id === me
  const mine = m.participants.find((p) => p.user_id === me)
  const owner = m.participants.find((p) => p.user_id === m.owner_id)?.name ?? 'Unknown'
  const canStart = isOwner && (m.status === 'setup' || m.status === 'locked')
  const copy = () => navigator.clipboard?.writeText(location.origin + `/meenoes/${id}`).then(() => toast('Link copied.'))
  return (
    <div>
      <PageHeader
        title={m.title} titleTestId="meenoe-title"
        meta={
          <>
            <Badge tone={meenoeTone[m.status]}>
              <span data-testid="meenoe-status" className="capitalize">{m.status}</span>
            </Badge>
            <span>{formatLabel(m.format)}</span>
            <Sep /><span>Owner {owner}</span>
            <Sep /><Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time}>{whenLabel(m).text}</time></Tooltip>
            <Sep /><span className="tabular-nums">{m.duration_minutes} min</span>
          </>
        }
        actions={
          <>
            {mine && mine.authority_level !== 'informed' && (
              <ButtonLink to={`/meenoes/${id}/mandate`} data-testid="open-mandate" variant={m.status === 'setup' && !mine.locked && !canStart ? 'primary' : 'secondary'}>
                <SquarePen aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                {mine.locked || m.status !== 'setup' ? 'View mandate' : mine.configured ? 'Edit mandate' : 'Write mandate'}
              </ButtonLink>
            )}
            {isOwner && m.status === 'setup' && (
              <Button onClick={() => lockAll.mutate()} loading={lockAll.isPending} data-testid="lock-all">
                <Lock aria-hidden className="h-4 w-4" strokeWidth={1.5} />Lock all
              </Button>
            )}
            {canStart && (
              <Button variant="primary" onClick={() => start.mutate()} loading={start.isPending} disabled={m.decision_summaries.length === 0} data-testid="start-now">
                {!start.isPending && <Play aria-hidden className="h-4 w-4" strokeWidth={1.5} />}Start now
              </Button>
            )}
            <Menu>
              <MenuTrigger asChild>
                <Button aria-label="More actions" className="w-8 px-0 pointer-coarse:w-11"><Ellipsis aria-hidden className="h-4 w-4" strokeWidth={1.5} /></Button>
              </MenuTrigger>
              <MenuContent align="end">
                <MenuItem asChild><Link to={`/meenoes/${id}/ledger`}><ScrollText aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Open the ledger</Link></MenuItem>
                <MenuItem asChild><a href={api.ledgerExportUrl(id)} download><Download aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Export the ledger (JSON)</a></MenuItem>
                <MenuSeparator />
                <MenuItem onSelect={copy}><Copy aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Copy link</MenuItem>
              </MenuContent>
            </Menu>
          </>
        }
      />
      <ErrorNote error={lockAll.error ?? start.error} />
      <LinkTabs
        label="Meenoe" className="mb-5"
        items={[
          { to: `/meenoes/${id}`, label: 'Overview', end: true, testid: 'tab-overview' },
          { to: `/meenoes/${id}/room`, label: 'Room', testid: 'open-room' },
          { to: `/meenoes/${id}/ledger`, label: 'Ledger', testid: 'tab-ledger' },
        ]}
      />
      <Outlet />
    </div>
  )
}

/* ---------------------------------------------------------------- overview */

function Invite({ m }: { m: Meenoe }) {
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [inviteId, setInviteId] = useState('')
  const [level, setLevel] = useState<Authority>('consulted')
  const invite = useMutation({
    mutationFn: () => api.invite(m.id, inviteId, level),
    onSuccess: () => { setInviteId(''); qc.invalidateQueries({ queryKey: ['meenoe', m.id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) },
  })
  const invitable = users.data?.filter((u) => !m.participants.some((p) => p.user_id === u.id)) ?? []
  if (!invitable.length) return null
  return (
    <form className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3" onSubmit={(e) => { e.preventDefault(); if (inviteId) invite.mutate() }}>
      <Select value={inviteId} onChange={(e) => setInviteId(e.target.value)} aria-label="Person to invite" className="min-w-48 flex-1">
        <option value="">Invite someone…</option>
        {invitable.map((u) => <option key={u.id} value={u.id}>{u.name}{u.title ? ` · ${u.title}` : ''}</option>)}
      </Select>
      <Select value={level} onChange={(e) => setLevel(e.target.value as Authority)} aria-label="Authority" className="w-36">
        <option value="consulted">Consulted</option><option value="decider">Decider</option><option value="informed">Informed</option>
      </Select>
      <Button type="submit" disabled={!inviteId} loading={invite.isPending}>Add</Button>
      <div className="w-full empty:hidden"><ErrorNote error={invite.error} /></div>
    </form>
  )
}

export function MeenoeOverview() {
  const { id = '' } = useParams()
  const me = useMyId()
  const nav = useNavigate()
  const { data: m } = useMeenoe(id)
  const cards = usePendingCards()
  if (!m) return null
  const isOwner = m.owner_id === me
  const live = m.status === 'running' || m.status === 'closed'
  const step = nextStep(m, me, cards.data ?? [])
  const locked = m.participants.filter((p) => p.locked).length
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid

  const decisionCols: Column<DecisionSummary>[] = [
    {
      id: 'title', header: 'Decision', sort: (d) => d.title,
      cell: (d) => live
        ? <Link to={`/meenoes/${id}/room?d=${d.id}`} className="font-medium text-fg hover:underline">{d.title}</Link>
        : <span className="font-medium text-fg">{d.title}</span>,
    },
    {
      id: 'decider', header: 'Decider', width: '12rem', hideBelow: 'sm',
      cell: (d) => <span className="flex items-center gap-2 text-sm"><Avatar name={nameOf(d.decider_id)} size="xs" />{nameOf(d.decider_id)}</span>,
    },
    { id: 'status', header: 'Status', width: '11rem', cell: (d) => { const s = decisionState(d.status, d.phase); return <Badge tone={s.tone}>{s.label}</Badge> } },
  ]
  const peopleCols: Column<Participant>[] = [
    {
      id: 'name', header: 'Person', sort: (p) => p.name,
      cell: (p) => (
        <span className="flex min-w-0 items-center gap-2.5">
          <Avatar name={p.name} size="sm" />
          <span className="min-w-0">
            <span className="block truncate font-medium text-fg">{p.name}{p.user_id === me && <span className="ml-1.5 font-normal text-muted">(you)</span>}</span>
            <span className="block truncate text-sm text-muted">{p.title || p.roles.join(', ') || '—'}</span>
          </span>
        </span>
      ),
    },
    {
      id: 'authority', header: 'Authority', width: '8rem', sort: (p) => p.authority_level,
      cell: (p) => <span className="text-sm text-fg">{AUTHORITY[p.authority_level]}{p.user_id === m.owner_id && <span className="text-muted"> · owner</span>}</span>,
    },
    {
      id: 'mandate', header: 'Mandate', width: '8rem',
      cell: (p) => p.locked ? <Badge tone="success" icon={Lock}>Locked</Badge> : p.configured ? <Badge tone="info">Ready</Badge> : <Badge>Not set</Badge>,
    },
    {
      id: 'agent', header: 'Agent', width: '9rem', hideBelow: 'md',
      cell: (p) => (
        <span className="flex items-center gap-2 text-sm">
          <Avatar name={p.name} agent userId={p.user_id} size="xs" />
          {p.agent_state === 'frozen' ? <Badge tone="warning">Frozen</Badge> : <span className="text-muted">Active</span>}
        </span>
      ),
    },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_19rem]">
      <div className="min-w-0 space-y-6">
        {step.needsMe && m.status !== 'closed' && (
          <Notice
            tone="warning"
            action={step.to && !step.to.endsWith(`/meenoes/${id}`) && <ButtonLink size="sm" variant="primary" to={step.to}>{step.to.startsWith('/inbox') ? 'Open card' : step.to.endsWith('/mandate') ? 'Open mandate' : 'Open'}</ButtonLink>}
          >
            <span className="font-medium">{step.text}.</span>{' '}
            {step.to?.startsWith('/inbox') && <span className="text-muted">The agents are waiting for your answer on the card.</span>}
            {m.status === 'setup' && <span className="text-muted">{locked} of {m.participants.length} mandates are locked; unlocked ones lock as they are at the start time.</span>}
            {m.status === 'locked' && <span className="text-muted">All mandates are locked. Start now or let it start <RelTime iso={m.start_time} />.</span>}
          </Notice>
        )}
        {m.objective && (
          <section aria-labelledby="objective">
            <h2 id="objective" className="mb-1 text-sm font-medium text-muted">Objective</h2>
            <p className="max-w-[72ch] text-md text-fg">{m.objective}</p>
          </section>
        )}
        <Panel>
          <PanelHeader title={`Decisions · ${decidedCount(m)} of ${m.decision_summaries.length} closed`} />
          <DataTable
            caption="Decisions" columns={decisionCols} rows={m.decision_summaries} rowKey={(d) => d.id}
            onOpen={live ? (d) => nav(`/meenoes/${id}/room?d=${d.id}`) : undefined}
            empty={<EmptyState compact icon={LayoutList} title="No decisions yet">A Meenoe needs at least one decision before it can start.</EmptyState>}
          />
        </Panel>
        <Panel>
          <PanelHeader title={`Participants · ${plural(m.participants.length, 'person', 'people')}`} action={<span className="text-sm text-muted tabular-nums">{locked}/{m.participants.length} locked</span>} />
          <div data-testid="participants">
            <DataTable caption="Participants" columns={peopleCols} rows={m.participants} rowKey={(p) => p.user_id}
              empty={<EmptyState compact icon={Users} title="Nobody invited yet" />} />
          </div>
          {isOwner && m.status === 'setup' && <Invite m={m} />}
        </Panel>
      </div>

      <aside className="min-w-0 space-y-6">
        <Panel>
          <PanelHeader title="Details" />
          <dl className="divide-y divide-border px-4 text-sm">
            {([
              ['Format', formatLabel(m.format)],
              ['Status', MEENOE_STATUS_LABEL[m.status]],
              ['Owner', nameOf(m.owner_id)],
              ['Starts', <time key="s" dateTime={m.start_time} title={fullDate(m.start_time)}>{new Date(m.start_time).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</time>],
              ['Duration', `${num(m.duration_minutes)} min`],
              ['Created', <RelTime key="c" iso={m.created_at} />],
            ] as const).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4 py-2">
                <dt className="text-muted">{k}</dt><dd className="text-right text-fg">{v}</dd>
              </div>
            ))}
          </dl>
        </Panel>
        {m.agenda.length > 0 && (
          <Panel>
            <PanelHeader title="Agenda" />
            <ol className="space-y-1.5 px-4 py-3 text-sm text-fg">
              {m.agenda.map((a, i) => (
                <li key={i} className="flex gap-2.5"><span className="w-4 shrink-0 text-right text-muted tabular-nums">{i + 1}</span>{a}</li>
              ))}
            </ol>
          </Panel>
        )}
        <Panel>
          <PanelHeader title="Constraints" action={<span className="text-xs text-muted">enforced by the runtime</span>} />
          <dl className="divide-y divide-border px-4 text-sm" data-testid="constraints">
            {m.constraints.map((c, i) => (
              <div key={i} className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-3 py-2">
                <dt className="flex items-center gap-1.5 text-muted"><Scale aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />{CONSTRAINT_KIND[c.kind] ?? c.kind}</dt>
                <dd className={cn('text-fg')}>{c.label}</dd>
              </div>
            ))}
            {m.constraints.length === 0 && <p className="py-3 text-muted">None. The agents argue freely within their mandates.</p>}
          </dl>
        </Panel>
      </aside>
    </div>
  )
}
