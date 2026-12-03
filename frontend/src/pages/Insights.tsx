import { FlowInsightsPanel } from '../components/flows/Flows'
import { TypeInsightsPanel } from '../components/measure/TypeInsights'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Bot, ChartLine, Check, Lightbulb, Star, Users } from 'lucide-react'
import { api, canAuditRole, isMissing, optional, useMe } from '../api/client'
import { useTrustMe, useTrustOrg, useTrustPending } from '../api/queries'
import TrendChart from '../components/TrendChart'
import {
  Badge, Button, DataTable, EmptyState, ErrorState, Input, PageHeader, Panel, PanelHeader, RelTime, Skeleton, SkeletonGroup, Stat,
  UrlTabs, useToast, type Column,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { monthLabel, num, pct } from '../lib/format'
import { timeReturned } from '../lib/timeReturned'
import { queueSuggestion, useQueuedSuggestions } from '../lib/suggestions'
import type { PendingRating, TrustHistoryRow, TrustOrg, TrustSuggestion } from '../types'

type Row = TrustOrg['users'][number]
const pctOrDash = (v: number | null | undefined) => (v == null ? '—' : pct(v))

/** 1 to 5, as a row of buttons. */
function Scale({ onPick, busy, label, testid }: { onPick: (n: number) => void; busy?: boolean; label: string; testid?: string }) {
  const { t } = useTranslation()
  return (
    <div role="group" aria-label={label} className="flex rounded-md border border-border-strong bg-panel shadow-panel" data-testid={testid}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" disabled={busy} onClick={() => onPick(n)} aria-label={t('trust.nOf5', { n })}
          className="h-7 w-7 border-l border-border text-sm text-muted tabular-nums first:rounded-l-md first:border-l-0 last:rounded-r-md hover:bg-hover hover:text-fg pointer-coarse:h-11 pointer-coarse:w-10">{n}</button>
      ))}
    </div>
  )
}

/** "Did your agent represent you?" with an optional note on what it got wrong; and the follow-up question later. */
function RatingPrompt({ r, followUp }: { r: PendingRating; followUp?: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [note, setNote] = useState('')
  const rate = useMutation({
    mutationFn: (score: number) => (followUp ? api.followUp(r.decision_id, score) : api.rate(r.decision_id, score, note.trim() || undefined)),
    onSuccess: () => toast(t('trust.thanks'), 'success'),
    onError: (e) => toast((e as Error).message, 'danger'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['trust'] }),
  })
  return (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3" data-testid={followUp ? 'followup-prompt' : 'rating-prompt'}>
      <Star aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-base text-fg">{followUp ? t('trust.followUpQ') : t('trust.ratingQ')} <span className="text-muted">· {r.decision_title}</span></p>
        <p className="text-sm text-muted">{r.extensyv_title}{r.chosen_option_label && ` · ${t('trust.chose', { label: r.chosen_option_label })}`}</p>
        {!followUp && (
          <Input aria-label={t('trust.noteLabel')} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('trust.notePlaceholder')} className="mt-2 h-7 max-w-md text-sm" maxLength={2000} />
        )}
      </div>
      <Scale onPick={(n) => rate.mutate(n)} busy={rate.isPending} label={t('trust.rateAria', { title: r.decision_title })} />
    </li>
  )
}

function Mine() {
  const { t } = useTranslation()
  const me = useTrustMe()
  const pending = useTrustPending()
  const sugg = useQuery({ queryKey: ['trust', 'suggestions'], queryFn: api.trustSuggestions, staleTime: 60_000, ...optional })
  const queued = useQueuedSuggestions()
  const toast = useToast()
  const d = me.data
  const ratings = pending.data?.ratings ?? []
  const followUps = pending.data?.follow_ups ?? []
  const history = d?.history ?? []
  const cols: Column<TrustHistoryRow>[] = [
    { id: 'title', header: t('trust.col.decision'), sort: (r) => r.decision_title, cell: (r) => <span className="min-w-0"><Link to={`/extensyvs/${r.extensyv_id}/room?d=${r.decision_id}`} className="block truncate font-medium text-fg hover:underline">{r.decision_title}</Link><span className="block truncate text-sm text-muted">{r.extensyv_title}</span></span> },
    { id: 'score', header: t('trust.col.score'), width: '6rem', align: 'right', sort: (r) => r.score ?? -1, cell: (r) => (r.score == null ? '—' : `${r.score}/5`) },
    { id: 'follow', header: t('trust.col.followUp'), width: '7rem', align: 'right', hideBelow: 'sm', cell: (r) => (r.follow_up_score == null ? '—' : `${r.follow_up_score}/5`) },
    { id: 'match', header: t('trust.col.match'), width: '9rem', hideBelow: 'md', cell: (r) => r.agent_matched_me == null ? <span className="text-faint">—</span> : <Badge tone={r.agent_matched_me ? 'success' : 'warning'}>{r.agent_matched_me ? t('trust.matched') : t('trust.differed')}</Badge> },
    { id: 'note', header: t('trust.col.note'), hideBelow: 'lg', cell: (r) => <span className="line-clamp-2 text-sm text-muted">{r.note ?? ''}</span> },
    { id: 'at', header: t('trust.col.rated'), width: '7rem', align: 'right', sort: (r) => r.rated_at ?? '', cell: (r) => (r.rated_at ? <RelTime iso={r.rated_at} className="text-sm text-muted" /> : '—') },
  ]
  if (me.missing) return <Panel><EmptyState icon={Bot} title={t('trust.meMissing')} /></Panel>
  const apply = (s: TrustSuggestion) => { queueSuggestion(s); toast(t('trust.applied'), 'success') }
  const isQueued = (s: TrustSuggestion) => queued.some((x) => x.kind === s.kind && x.text === s.text)
  return (
    <div className="mt-4 space-y-6">
      {me.isPending && <SkeletonGroup className="h-20"><Skeleton className="h-20 w-full rounded-lg" /></SkeletonGroup>}
      {!!me.error && !me.missing && <Panel><ErrorState error={me.error} onRetry={() => me.refetch()} /></Panel>}
      {d && (
        <Panel className="grid grid-cols-2 gap-px overflow-hidden bg-border lg:grid-cols-4 [&>*]:bg-panel" data-testid="trust-me">
          <Stat label={t('trust.myScore')} value={d.average_score == null ? '—' : num(d.average_score, { maximumFractionDigits: 1 })} unit={d.average_score == null ? undefined : '/ 5'} hint={t('trust.ratings', { count: d.ratings_count })} />
          <Stat label={t('trust.alignment')} value={pctOrDash(d.alignment_rate)} hint={t('trust.samples', { count: d.alignment_samples ?? 0 })} />
          <Stat label={t('trust.followUpAvg')} value={d.follow_up_average == null ? '—' : num(d.follow_up_average, { maximumFractionDigits: 1 })} unit={d.follow_up_average == null ? undefined : '/ 5'} hint={t('trust.followUpHint')} />
          <Stat label={t('trust.pending')} value={num(d.pending_count ?? ratings.length)} hint={t('trust.pendingHint')} />
        </Panel>
      )}
      {(ratings.length > 0 || followUps.length > 0) && (
        <Panel>
          <PanelHeader title={t('trust.toRate', { count: ratings.length + followUps.length })} />
          <ul className="divide-y divide-border">
            {ratings.map((r) => <RatingPrompt key={r.decision_id} r={r} />)}
            {followUps.map((r) => <RatingPrompt key={`f-${r.decision_id}`} r={r} followUp />)}
          </ul>
        </Panel>
      )}
      {!isMissing(sugg.error) && (
        <Panel data-testid="suggestions">
          <PanelHeader title={<span className="flex items-center gap-2"><Lightbulb aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('trust.suggestions')}</span>}
            action={sugg.data && <span className="text-xs text-muted">{t('trust.basedOn', { ratings: sugg.data.based_on.ratings, mismatches: sugg.data.based_on.mismatches })}</span>} />
          {sugg.isPending && <div className="p-4"><Skeleton className="h-10" /></div>}
          {sugg.data && sugg.data.suggestions.length === 0 && <EmptyState compact icon={Lightbulb} title={t('trust.noSuggestions')}>{t('trust.noSuggestionsBody')}</EmptyState>}
          <ul className="divide-y divide-border">
            {sugg.data?.suggestions.map((s, i) => (
              <li key={i} className="flex flex-wrap items-start gap-3 px-4 py-3" data-testid="suggestion">
                <Badge dot={false}>{t(`trust.kind.${s.kind}`, { defaultValue: s.kind })}</Badge>
                <div className="min-w-0 flex-1">
                  <p className="text-base text-fg">{s.text}</p>
                  <p className="mt-0.5 text-sm text-muted">{s.reason}</p>
                </div>
                {isQueued(s)
                  ? <Badge tone="success" icon={Check}>{t('trust.queued')}</Badge>
                  : <Button size="sm" onClick={() => apply(s)} data-testid="apply-suggestion">{t('trust.apply')}</Button>}
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <Panel>
        <PanelHeader title={t('trust.history')} />
        <DataTable caption={t('trust.history')} columns={cols} rows={d ? history : undefined} rowKey={(r) => r.decision_id} loading={me.isPending} initialSort={{ id: 'at', dir: 'desc' }}
          empty={<EmptyState compact icon={Star} title={t('trust.noHistory')}>{t('trust.noHistoryBody')}</EmptyState>} />
      </Panel>
    </div>
  )
}

function Org() {
  const { t } = useTranslation()
  const org = useTrustOrg()
  const d = org.data
  const months = d?.trend ?? []
  const returned = timeReturned(months, d?.hours_returned)
  const cols: Column<Row>[] = [
    { id: 'name', header: t('trust.col.person'), sort: (r) => r.name, cell: (r) => <span className="font-medium text-fg">{r.name}</span> },
    { id: 'n', header: t('trust.col.ratings'), align: 'right', width: '7rem', sort: (r) => r.ratings_count, cell: (r) => num(r.ratings_count) },
    { id: 'avg', header: t('trust.col.representation'), align: 'right', width: '9rem', sort: (r) => r.average_score ?? -1, cell: (r) => (r.average_score == null ? '—' : `${num(r.average_score, { maximumFractionDigits: 1 })} / 5`) },
    { id: 'align', header: t('trust.col.agentAlignment'), align: 'right', width: '9rem', sort: (r) => r.agent_alignment_rate ?? -1, cell: (r) => pctOrDash(r.agent_alignment_rate) },
  ]
  if (org.missing && !org.isPending) return <Panel className="mt-4"><EmptyState icon={ChartLine} title={t('trust.orgMissing')}>{t('trust.orgMissingBody')}</EmptyState></Panel>
  return (
    <div className="mt-4 space-y-6">
      {!!org.error && !d && <Panel><ErrorState error={org.error} onRetry={() => org.refetch()} /></Panel>}
      {org.isPending && (
        <SkeletonGroup className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-border lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <div key={i} className="space-y-2 bg-panel p-4"><Skeleton className="h-3 w-24" /><Skeleton className="h-6 w-16" /></div>)}
        </SkeletonGroup>
      )}
      {d && (
        <>
          <Panel className="grid grid-cols-2 gap-px overflow-hidden bg-border lg:grid-cols-4 [&>*]:bg-panel" data-testid="trust-org">
            <Stat label={t('trust.hoursThisMonth')} value={num(returned?.thisMonth ?? 0, { maximumFractionDigits: 1 })} unit="h"
              delta={returned?.lastMonth != null ? Math.round((returned.thisMonth - returned.lastMonth) * 10) / 10 : null} deltaLabel={t('trust.hVsLast')} />
            <Stat label={t('trust.decided')} value={num(d.decided)} hint={t('trust.decidedHint', { total: num(d.decisions), passes: num(d.average_iterations ?? 0, { maximumFractionDigits: 1 }) })} />
            <Stat label={t('trust.representation')} value={d.average_score == null ? '—' : num(d.average_score, { maximumFractionDigits: 1 })} unit={d.average_score == null ? undefined : '/ 5'} hint={t('trust.ratings', { count: d.ratings_count })} />
            <Stat label={t('trust.deciderAlignment')} value={pctOrDash(d.decider_alignment_rate)} hint={t('trust.interventions', { count: d.human_interventions })} />
          </Panel>
          <div className="grid gap-6 xl:grid-cols-2">
            <Panel>
              <PanelHeader title={t('trust.hoursByMonth')} />
              <div className="px-4 py-3">
                {months.length ? <TrendChart label={t('trust.hoursByMonth')} unit="h" points={months.slice(-12).map((m) => ({ label: monthLabel(m.month), value: m.hours_returned ?? 0 }))} />
                  : <p className="text-sm text-muted">{t('trust.noTrend')}</p>}
              </div>
            </Panel>
            <Panel>
              <PanelHeader title={t('trust.alignmentByMonth')} />
              <div className="px-4 py-3">
                {months.length ? <TrendChart label={t('trust.alignmentByMonth')} unit="%" format={(v) => num(v, { maximumFractionDigits: 0 })}
                  points={months.slice(-12).map((m) => ({ label: monthLabel(m.month), value: m.decider_alignment_rate == null ? null : m.decider_alignment_rate * 100 }))} />
                  : <p className="text-sm text-muted">{t('trust.noTrend')}</p>}
              </div>
            </Panel>
          </div>
          <Panel>
            <PanelHeader title={<span className="flex items-center gap-2"><Users aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('trust.byPerson')}</span>} />
            <DataTable caption={t('trust.byPerson')} columns={cols} rows={d.users} rowKey={(r) => r.user_id} initialSort={{ id: 'name', dir: 'asc' }}
              empty={<EmptyState compact icon={Users} title={t('trust.noRatings')}>{t('trust.noRatingsBody')}</EmptyState>} />
          </Panel>
          <TypeInsightsPanel />
          <FlowInsightsPanel />
        </>
      )}
    </div>
  )
}

/** How well agents represent people, how often deciders follow the card, and the time returned. */
export default function Insights() {
  const { t } = useTranslation()
  const role = useMe().data?.membership.role
  const me = useTrustMe()
  const org = useTrustOrg()
  useBreadcrumbs([{ label: t('nav.insights') }])
  const auditor = canAuditRole(role)
  const verdict = auditor && org.data
    ? t('trust.verdictOrg', { hours: num(org.data.hours_returned, { maximumFractionDigits: 1 }) })
    : me.data?.average_score != null ? t('trust.verdictMe', { score: num(me.data.average_score, { maximumFractionDigits: 1 }) }) : t('nav.insights')
  return (
    <div>
      <PageHeader title={verdict} meta={<span>{t('trust.lead')}</span>} />
      {auditor ? (
        <UrlTabs label={t('nav.insights')} defaultValue="me" items={[{ value: 'me', label: t('trust.tabMine'), testid: 'insights-me' }, { value: 'org', label: t('trust.tabOrg'), testid: 'insights-org' }]}>
          {(tab) => (tab === 'org' ? <Org /> : <Mine />)}
        </UrlTabs>
      ) : <Mine />}
    </div>
  )
}
