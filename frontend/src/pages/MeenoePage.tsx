import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom'
import {
  Copy, Download, Ellipsis, FileText, LayoutList, Lock, MessageCircleQuestionMark, Play, Plus, ScrollText, Scale, SquarePen, Users,
} from 'lucide-react'
import { api, isAdminRole, isMissing, optional, useMe, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { usePendingCards } from '../api/queries'
import {
  Avatar, Badge, Button, ButtonLink, ConfirmButton, DataTable, Dialog, EmptyState, ErrorNote, ErrorState, Ghost, IconButton, LinkTabs, Menu,
  MenuContent, MenuItem, MenuSeparator, MenuTrigger, Notice, PageHeader, Panel, PanelHeader, RelTime, Select, Sep, Skeleton,
  SkeletonGroup, useToast, type Column,
} from '../components/ui'
import { Tooltip } from '../components/ui/overlay'
import { useBreadcrumbs } from '../components/shell/crumbs'
import DecisionForm, { blankDecision, isReady, toDecisionInput, type DecisionDraft } from '../components/governance/DecisionForm'
import ExportPreview from '../components/governance/ExportPreview'
import { ShadowPanel } from '../components/measure/ShadowPanel'
import TallyBar from '../components/governance/TallyBar'
import FormatStateChip from '../components/formats/FormatStateChip'
import { GuestChip, GuestPanel } from '../components/guests/Guests'
import { MEENOE_STATUS_LABEL, decisionState, formatLabel, fullDate, meenoeTone, num } from '../lib/format'
import { decidedCount, isDecisionFormat, nextStep, whenLabel } from '../lib/meenoe'
import { locale } from '../i18n'
import type { Authority, DecisionSummary, Meenoe, Participant } from '../types'

export function useMeenoe(id: string) {
  const poll = usePollWhenOffline()
  return useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id), refetchInterval: poll, enabled: !!id })
}

/** The format view (entries, state, outcome) of a format Meenoe. */
export function useFormatView(id: string, enabled = true) {
  const poll = usePollWhenOffline()
  const q = useQuery({ queryKey: ['format', id], queryFn: () => api.formatView(id), refetchInterval: poll, enabled: !!id && enabled, ...optional })
  return { ...q, missing: isMissing(q.error) }
}

function HeaderSkeleton() {
  return (
    <SkeletonGroup className="mb-6 space-y-2" label="…">
      <Skeleton className="h-7 w-72" />
      <Skeleton className="h-4 w-96 max-w-full" />
      <Skeleton className="mt-5 h-8 w-64" />
    </SkeletonGroup>
  )
}

const TABS = ['outcome', 'room', 'actions', 'flow', 'followups', 'documents', 'ledger'] as const
type Tab = (typeof TABS)[number]

/** The Meenoe header and its tabs (routes, so each is a link); the tab renders below. In the Room the header
 * collapses to one line so the three panes get the height. */
export default function MeenoeLayout() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const role = useMe().data?.membership.role
  const qc = useQueryClient()
  const toast = useToast()
  const loc = useLocation()
  const { data: m, error, refetch } = useMeenoe(id)
  const [minutes, setMinutes] = useState(false)
  const seg = loc.pathname.split('/')[3] as Tab | undefined
  const tab: Tab | null = seg && (TABS as readonly string[]).includes(seg) ? seg : null
  useBreadcrumbs([
    { label: t('nav.meenoes'), to: '/meenoes' },
    { label: m?.title ?? t('meenoe.fallbackTitle'), to: tab ? `/meenoes/${id}` : undefined },
    ...(tab ? [{ label: t(`meenoe.tab.${tab}`) }] : []),
  ])
  const refresh = () => { qc.invalidateQueries({ queryKey: ['meenoe', id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) }
  const lockAll = useMutation({ mutationFn: () => api.lockAll(id), onSuccess: () => { refresh(); toast(t('meenoe.toast.locked'), 'success') } })
  const start = useMutation({ mutationFn: () => api.start(id), onSuccess: () => { refresh(); toast(t('meenoe.toast.started'), 'success') } })
  if (error) return <ErrorState error={error} title={t('meenoe.loadFailed')} onRetry={() => refetch()} />
  if (!m) return <HeaderSkeleton />
  const isOwner = m.owner_id === me
  const mine = m.participants.find((p) => p.user_id === me)
  const owner = m.participants.find((p) => p.user_id === m.owner_id)?.name ?? t('common.unknown')
  const decisionFormat = isDecisionFormat(m)
  // A decision Meenoe with nothing on the agenda cannot be locked or started: locking freezes it with no way back,
  // and starting closes it on the spot. Start is disabled for it, so the ghost says why: no dead end.
  const emptyAgenda = decisionFormat && m.status === 'setup' && m.decision_summaries.length === 0
  const canStart = isOwner && (m.status === 'setup' || m.status === 'locked')
  // Locking is the point of no return for mandates, and an unconfigured one is not a neutral default: those agents
  // are agreeable, so the room converges on something nobody argued for and the confidence is unearned. So locking
  // with empty mandates asks first, naming who is missing, instead of doing it silently in one click.
  const emptyMandates = m.participants.filter((p) => p.authority_level !== 'informed' && !p.configured)

  const room = tab === 'room'
  const copy = () => navigator.clipboard?.writeText(location.origin + `/meenoes/${id}`).then(() => toast(t('meenoe.toast.copied')))
  const actions = (
    <>
      {mine && mine.authority_level !== 'informed' && (
        <ButtonLink to={`/meenoes/${id}/mandate`} data-testid="open-mandate" size={room ? 'sm' : 'md'} variant={m.status === 'setup' && !mine.locked && !canStart ? 'primary' : 'secondary'}>
          <SquarePen aria-hidden className="h-4 w-4" strokeWidth={1.5} />
          {m.status === 'running' ? t('meenoe.amendMandate') : mine.locked || m.status !== 'setup' ? t('meenoe.viewMandate') : mine.configured ? t('meenoe.editMandate') : t('meenoe.writeMandate')}
        </ButtonLink>
      )}
      {isOwner && m.status === 'setup' && !room && (
        emptyMandates.length ? (
          <ConfirmButton
            title={t('meenoe.lockEmpty.title', { count: emptyMandates.length })}
            body={t('meenoe.lockEmpty.body', { names: emptyMandates.map((p) => p.name).join(', ') })}
            confirmLabel={t('meenoe.lockEmpty.confirm')} onConfirm={() => lockAll.mutate()} data-testid="lock-all">
            <Lock aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('meenoe.lockAll')}
          </ConfirmButton>
        ) : (
          <Button onClick={() => lockAll.mutate()} loading={lockAll.isPending} data-testid="lock-all">
            <Lock aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('meenoe.lockAll')}
          </Button>
        )
      )}
      {canStart && (
        <Button variant="primary" size={room ? 'sm' : 'md'} onClick={() => start.mutate()} loading={start.isPending} disabled={emptyAgenda} data-testid="start-now">
          {!start.isPending && <Play aria-hidden className="h-4 w-4" strokeWidth={1.5} />}{t('meenoe.startNow')}
        </Button>
      )}
      <Menu>
        <MenuTrigger asChild>
          <IconButton aria-label={t('meenoe.more')} variant="secondary" size={room ? 'sm' : 'md'} data-testid="meenoe-more"><Ellipsis aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
        </MenuTrigger>
        <MenuContent align="end">
          <MenuItem onSelect={() => setMinutes(true)} data-testid="minutes"><FileText aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.minutes')}</MenuItem>
          <MenuItem asChild><a href={api.minutesUrl(id, 'pdf')} target="_blank" rel="noopener"><Download aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.minutesPdf')}</a></MenuItem>
          <MenuSeparator />
          <MenuItem asChild><Link to={`/meenoes/${id}/ledger`}><ScrollText aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.openLedger')}</Link></MenuItem>
          <MenuItem asChild><a href={api.ledgerExportUrl(id)} download><Download aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.exportLedger')}</a></MenuItem>
          <MenuSeparator />
          <MenuItem onSelect={copy}><Copy aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.copyLink')}</MenuItem>
        </MenuContent>
      </Menu>
    </>
  )
  const tabs = (
    <LinkTabs
      label={t('meenoe.tabsLabel')} className={room ? 'mb-3' : 'mb-5'}
      items={[
        { to: `/meenoes/${id}`, label: t('meenoe.tab.overview'), end: true, testid: 'tab-overview' },
        ...(!decisionFormat ? [{ to: `/meenoes/${id}/outcome`, label: t('meenoe.tab.outcome'), testid: 'tab-outcome' }] : []),
        { to: `/meenoes/${id}/room`, label: t('meenoe.tab.room'), testid: 'open-room' },
        { to: `/meenoes/${id}/actions`, label: t('meenoe.tab.actions'), testid: 'tab-actions' },
        { to: `/meenoes/${id}/flow`, label: t('meenoe.tab.flow'), testid: 'tab-flow' },
        { to: `/meenoes/${id}/followups`, label: t('meenoe.tab.followups'), testid: 'tab-followups' },
        { to: `/meenoes/${id}/documents`, label: t('meenoe.tab.documents'), testid: 'tab-documents' },
        { to: `/meenoes/${id}/ledger`, label: t('meenoe.tab.ledger'), testid: 'tab-ledger' },
      ]}
    />
  )
  const statusChip = (
    <Badge tone={meenoeTone[m.status]}><span data-testid="meenoe-status" className="sr-only">{m.status}</span><span aria-hidden>{MEENOE_STATUS_LABEL[m.status]}</span></Badge>
  )
  const exportDialog = (
    <ExportPreview open={minutes} onClose={() => setMinutes(false)} title={t('meenoe.minutesTitle', { title: m.title })} htmlUrl={api.minutesUrl(id, 'html')} pdfUrl={api.minutesUrl(id, 'pdf')} />
  )
  if (room) {
    // compact: one line of title and meta, sticky, so the thread gets the height
    return (
      <div className="flex flex-col lg:-mt-2 lg:-mb-14 lg:h-[calc(100dvh-48px-16px-16px)]">
        <header className="flex min-w-0 shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 pb-2">
          <h1 className="min-w-0 truncate text-lg font-semibold text-fg" data-testid="meenoe-title">{m.title}</h1>
          <div className="flex min-w-0 flex-1 items-center gap-x-2 overflow-hidden text-sm whitespace-nowrap text-muted max-sm:basis-full">
            {statusChip}<span className="truncate">{formatLabel(m.format)}</span><Sep /><span className="truncate">{t('meenoe.ownerIs', { name: owner })}</span>
            <Sep /><Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time} className="truncate">{whenLabel(m).text}</time></Tooltip>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">{actions}</div>
        </header>
        <ErrorNote error={lockAll.error ?? start.error} />
        {tabs}
        <div className="min-h-0 flex-1"><Outlet /></div>
        {exportDialog}
      </div>
    )
  }
  return (
    <div>
      <PageHeader
        title={m.title} titleTestId="meenoe-title"
        meta={
          <>
            {statusChip}
            <span>{formatLabel(m.format)}</span>
            <Sep /><span>{t('meenoe.ownerIs', { name: owner })}</span>
            <Sep /><Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time}>{whenLabel(m).text}</time></Tooltip>
            <Sep /><span className="tabular-nums">{t('common.minutes', { count: m.duration_minutes })}</span>
          </>
        }
        actions={actions}
      />
      <Ghost className="mb-3">{t(emptyAgenda ? 'meenoe.ghost.setupEmpty' : `meenoe.ghost.${m.status}`)}</Ghost>
      <ErrorNote error={lockAll.error ?? start.error} />
      {tabs}
      <Outlet />
      {exportDialog}
      {role && !isAdminRole(role) && null}
    </div>
  )
}

/* ---------------------------------------------------------------- overview */

function Invite({ m }: { m: Meenoe }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [inviteId, setInviteId] = useState('')
  const [level, setLevel] = useState<Authority>('consulted')
  const invite = useMutation({
    mutationFn: () => api.invite(m.id, inviteId, level),
    onSuccess: () => { setInviteId(''); qc.invalidateQueries({ queryKey: ['meenoe', m.id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) },
  })
  const invitable = users.data?.filter((u) => !u.guest && !m.participants.some((p) => p.user_id === u.id)) ?? []
  if (!invitable.length) return null
  return (
    <form className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3" onSubmit={(e) => { e.preventDefault(); if (inviteId) invite.mutate() }}>
      <Select value={inviteId} onChange={(e) => setInviteId(e.target.value)} aria-label={t('meenoe.invitePerson')} className="min-w-48 flex-1">
        <option value="">{t('meenoe.inviteSomeone')}</option>
        {invitable.map((u) => <option key={u.id} value={u.id}>{u.name}{u.title ? ` · ${u.title}` : ''}</option>)}
      </Select>
      <Select value={level} onChange={(e) => setLevel(e.target.value as Authority)} aria-label={t('meenoe.authority')} className="w-36">
        {(['consulted', 'decider', 'informed'] as const).map((a) => <option key={a} value={a}>{t(`authority.${a}`)}</option>)}
      </Select>
      <Button type="submit" disabled={!inviteId} loading={invite.isPending}>{t('common.add')}</Button>
      <div className="w-full empty:hidden"><ErrorNote error={invite.error} /></div>
    </form>
  )
}

/** "Add decision" on a Meenoe in setup: the same form as in Setup, with the voting rules for governance. */
function AddDecision({ m }: { m: Meenoe }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [d, setD] = useState<DecisionDraft>(() => blankDecision(m.owner_id, m.format === 'governance' ? 'majority' : 'single'))
  const create = useMutation({
    mutationFn: () => api.createDecision(m.id, toDecisionInput(d)),
    onSuccess: () => {
      toast(t('meenoe.decisionAdded'), 'success'); setOpen(false)
      setD(blankDecision(m.owner_id, m.format === 'governance' ? 'majority' : 'single'))
      qc.invalidateQueries({ queryKey: ['meenoe', m.id] }); qc.invalidateQueries({ queryKey: ['decisions', m.id] })
    },
  })
  const people = m.participants.map((p) => ({ id: p.user_id, name: p.name, informed: p.authority_level === 'informed' }))
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)} data-testid="add-decision"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('meenoe.addDecision')}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('meenoe.addDecision')} size="lg"
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="primary" disabled={!isReady(d)} loading={create.isPending} onClick={() => create.mutate()} data-testid="add-decision-save">{t('meenoe.addDecision')}</Button>
        </>}>
        <div className="max-h-[62vh] space-y-3 overflow-y-auto pr-1">
          <DecisionForm value={d} onChange={(p) => setD({ ...d, ...p })} people={people} index={0} governance />
          <ErrorNote error={create.error} />
        </div>
      </Dialog>
    </>
  )
}

/** Check-in counts by status: the owner sees how often agents had to ask (never the questions themselves). */
function CheckinCounts({ m }: { m: Meenoe }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['meenoe-checkins', m.id], queryFn: () => api.meenoeCheckins(m.id), ...optional })
  const counts = q.data?.counts
  if (!counts) return null
  const order = ['pending', 'defaulted', 'answered', 'expired']
  const total = Object.values(counts).reduce((a, b) => a + b, 0)
  return (
    <Panel data-testid="checkin-counts">
      <PanelHeader title={<span className="flex items-center gap-2"><MessageCircleQuestionMark aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('meenoe.checkins.title')}</span>} action={<span className="text-sm text-muted tabular-nums">{num(total)}</span>} />
      <dl className="grid grid-cols-2 gap-px bg-border [&>div]:bg-panel">
        {order.map((s) => (
          <div key={s} className="px-4 py-2.5"><dt className="text-xs text-muted">{t(`meenoe.checkins.${s}`)}</dt><dd className="text-lg font-semibold text-fg tabular-nums">{num(counts[s] ?? 0)}</dd></div>
        ))}
      </dl>
      <p className="border-t border-border px-4 py-2 text-xs text-muted">{t('meenoe.checkins.private')}</p>
    </Panel>
  )
}

function FormatPanel({ m }: { m: Meenoe }) {
  const { t } = useTranslation()
  const f = useFormatView(m.id)
  if (f.missing || !f.data) return null
  return (
    <Panel>
      <PanelHeader title={formatLabel(m.format)} action={<FormatStateChip state={f.data.state} />} />
      <div className="space-y-3 px-4 py-3">
        <p className="text-sm text-muted">{t(`formats.produces.${m.format}`)}</p>
        <ol className="space-y-1 text-sm text-fg">
          {f.data.spec.rounds.map((r, i) => <li key={i} className="flex gap-2"><span className="w-4 text-right text-muted tabular-nums">{i}</span>{r.replace(/^R\d+\s*/, '')}</li>)}
        </ol>
        {(f.data.state === 'outcome_ready' || f.data.state === 'approved') && (
          <ButtonLink to={`/meenoes/${m.id}/outcome`} size="sm" variant={f.data.state === 'outcome_ready' && m.owner_id ? 'primary' : 'secondary'}>{t('meenoe.openOutcome')}</ButtonLink>
        )}
      </div>
    </Panel>
  )
}

export function MeenoeOverview() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const role = useMe().data?.membership.role
  const nav = useNavigate()
  const { data: m } = useMeenoe(id)
  const cards = usePendingCards()
  if (!m) return null
  const isOwner = m.owner_id === me
  const decisionFormat = isDecisionFormat(m)
  const live = m.status === 'running' || m.status === 'closed'
  const step = nextStep(m, me, cards.data ?? [])
  const locked = m.participants.filter((p) => p.locked).length
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid
  const decisionCols: Column<DecisionSummary>[] = [
    {
      id: 'title', header: t('meenoe.col.decision'), sort: (d) => d.title,
      cell: (d) => live
        ? <Link to={`/meenoes/${id}/room?d=${d.id}`} className="font-medium text-fg hover:underline">{d.title}</Link>
        : <span className="font-medium text-fg">{d.title}</span>,
    },
    {
      id: 'rule', header: t('meenoe.col.how'), width: '13rem', hideBelow: 'sm',
      cell: (d) => d.rule && d.rule !== 'single'
        ? (d.tally ? <TallyBar tally={d.tally} labels={{}} compact /> : <Badge dot={false}>{t(`governance.rule.${d.rule}`)}</Badge>)
        : <span className="flex items-center gap-2 text-sm"><Avatar name={nameOf(d.decider_id)} size="xs" />{nameOf(d.decider_id)}</span>,
    },
    { id: 'status', header: t('meenoe.col.status'), width: '11rem', cell: (d) => { const s = decisionState(d.status, d.phase); return <Badge tone={s.tone}>{s.label}</Badge> } },
  ]
  const peopleCols: Column<Participant>[] = [
    {
      id: 'name', header: t('meenoe.col.person'), sort: (p) => p.name,
      cell: (p) => (
        <span className="flex min-w-0 items-center gap-2.5">
          <Avatar name={p.name} size="sm" />
          <span className="min-w-0">
            <span className="flex items-center gap-1.5 truncate font-medium text-fg">{p.name}{p.user_id === me && <span className="font-normal text-muted">{t('common.you')}</span>}{p.is_guest && <GuestChip />}</span>
            <span className="block truncate text-sm text-muted">{p.title || p.roles.join(', ') || '—'}</span>
          </span>
        </span>
      ),
    },
    {
      id: 'authority', header: t('meenoe.col.authority'), width: '8rem', sort: (p) => p.authority_level,
      cell: (p) => <span className="text-sm text-fg">{t(`authority.${p.authority_level}`)}{p.user_id === m.owner_id && <span className="text-muted"> · {t('meenoe.owner')}</span>}</span>,
    },
    {
      id: 'mandate', header: t('meenoe.col.mandate'), width: '8rem',
      cell: (p) => p.locked ? <Badge tone="success" icon={Lock}>{t('meenoe.mandate.locked')}</Badge> : p.configured ? <Badge tone="info">{t('meenoe.mandate.ready')}</Badge> : <Badge>{t('meenoe.mandate.notSet')}</Badge>,
    },
    {
      id: 'agent', header: t('meenoe.col.agent'), width: '9rem', hideBelow: 'md',
      cell: (p) => (
        <span className="flex items-center gap-2 text-sm">
          <Avatar name={p.name} agent userId={p.user_id} size="xs" />
          {p.agent_state === 'frozen' ? <Badge tone="warning">{t('meenoe.agent.frozen')}</Badge> : <span className="text-muted">{t('meenoe.agent.active')}</span>}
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
            action={step.to && !step.to.endsWith(`/meenoes/${id}`) && <ButtonLink size="sm" variant="primary" to={step.to}>{step.to.startsWith('/inbox') ? t('meenoe.openCard') : step.to.endsWith('/mandate') ? t('meenoe.openMandate') : t('common.open')}</ButtonLink>}
          >
            <span className="font-medium">{step.text}.</span>{' '}
            {step.to?.startsWith('/inbox') && <span className="text-muted">{t('meenoe.notice.card')}</span>}
            {m.status === 'setup' && <span className="text-muted">{t('meenoe.notice.setup', { locked, total: m.participants.length })}</span>}
            {m.status === 'locked' && <span className="text-muted">{t('meenoe.notice.locked')} <RelTime iso={m.start_time} />.</span>}
          </Notice>
        )}
        {m.shadow && <ShadowPanel meenoeId={id} isOwner={isOwner} me={me} />}
        {m.objective && (
          <section aria-labelledby="objective">
            <h2 id="objective" className="mb-1 text-sm font-medium text-muted">{t('meenoe.objective')}</h2>
            <p className="max-w-[72ch] text-md text-fg">{m.objective}</p>
          </section>
        )}
        {(decisionFormat || m.decision_summaries.length > 0) && (
          <Panel>
            <PanelHeader
              title={t('meenoe.decisionsClosed', { closed: decidedCount(m), total: m.decision_summaries.length })}
              action={isOwner && m.status === 'setup' && decisionFormat && <AddDecision m={m} />}
            />
            <DataTable
              caption={t('meenoe.col.decision')} columns={decisionCols} rows={m.decision_summaries} rowKey={(d) => d.id}
              onOpen={live ? (d) => nav(`/meenoes/${id}/room?d=${d.id}`) : undefined}
              empty={<EmptyState compact icon={LayoutList} title={t('meenoe.noDecisions')}>{t('meenoe.noDecisionsBody')}</EmptyState>}
            />
          </Panel>
        )}
        <Panel>
          <PanelHeader title={t('meenoe.participants', { count: m.participants.length })} action={<span className="text-sm text-muted tabular-nums">{t('meenoe.lockedOf', { locked, total: m.participants.length })}</span>} />
          <div data-testid="participants">
            <DataTable caption={t('meenoe.participantsCaption')} columns={peopleCols} rows={m.participants} rowKey={(p) => p.user_id}
              empty={<EmptyState compact icon={Users} title={t('meenoe.nobody')} />} />
          </div>
          {isOwner && m.status === 'setup' && <Invite m={m} />}
          {/* GET /guests is for the Meenoe owner and admins only; everyone else sees the chip in the table above */}
          {(isOwner || isAdminRole(role)) && <GuestPanel m={m} canManage />}
        </Panel>
      </div>

      <aside className="min-w-0 space-y-6">
        {!decisionFormat && <FormatPanel m={m} />}
        <Panel>
          <PanelHeader title={t('meenoe.details')} />
          <dl className="divide-y divide-border px-4 text-sm">
            {([
              [t('meenoe.detail.format'), formatLabel(m.format)],
              [t('meenoe.detail.effort'), m.effort ? `${t(`formats.effort.${m.effort}`)}${m.effort_auto ? ` · ${t('formats.effort.auto').toLowerCase()}` : ''}` : '—'],
              [t('meenoe.detail.status'), MEENOE_STATUS_LABEL[m.status]],
              [t('meenoe.detail.owner'), nameOf(m.owner_id)],
              [t('meenoe.detail.starts'), <time key="s" dateTime={m.start_time} title={fullDate(m.start_time)}>{new Date(m.start_time).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })}</time>],
              [t('meenoe.detail.duration'), t('common.minutes', { count: m.duration_minutes })],
              [t('meenoe.detail.created'), <RelTime key="c" iso={m.created_at} />],
            ] as const).map(([k, v]) => (
              <div key={String(k)} className="flex justify-between gap-4 py-2">
                <dt className="text-muted">{k}</dt><dd className="text-right text-fg">{v}</dd>
              </div>
            ))}
          </dl>
        </Panel>
        {isOwner && <CheckinCounts m={m} />}
        {m.agenda.length > 0 && (
          <Panel>
            <PanelHeader title={t('meenoe.agenda')} />
            <ol className="space-y-1.5 px-4 py-3 text-sm text-fg">
              {m.agenda.map((a, i) => (
                <li key={i} className="flex gap-2.5"><span className="w-4 shrink-0 text-right text-muted tabular-nums">{i + 1}</span>{a}</li>
              ))}
            </ol>
          </Panel>
        )}
        <Panel>
          <PanelHeader title={t('meenoe.constraints')} action={<span className="text-xs text-muted">{t('meenoe.enforced')}</span>} />
          <dl className="divide-y divide-border px-4 text-sm" data-testid="constraints">
            {m.constraints.map((c, i) => (
              <div key={i} className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-3 py-2">
                <dt className="flex items-center gap-1.5 text-muted"><Scale aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />{t(`setup.constraint.short.${c.kind}`, { defaultValue: c.kind })}</dt>
                <dd className="text-fg">{c.label}</dd>
              </div>
            ))}
            {m.constraints.length === 0 && <p className="py-3 text-muted">{t('meenoe.noConstraints')}</p>}
          </dl>
        </Panel>
      </aside>
    </div>
  )
}
