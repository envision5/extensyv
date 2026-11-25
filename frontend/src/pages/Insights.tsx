import { ChartLine, Users } from 'lucide-react'
import { useTrustOrg } from '../api/queries'
import {
  DataTable, EmptyState, ErrorState, PageHeader, Panel, PanelHeader, Skeleton, SkeletonGroup, Sparkline, Stat, type Column,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { monthLabel, num } from '../lib/format'
import type { TrustOrg } from '../types'

type Row = TrustOrg['users'][number]
const pctOrDash = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`)

/** How well agents represent people, how often deciders follow the card, and the time returned. */
export default function Insights() {
  const org = useTrustOrg()
  useBreadcrumbs([{ label: 'Insights' }])
  const d = org.data
  const months = d?.trend ?? []
  const cur = months[months.length - 1]
  const prev = months[months.length - 2]
  const cols: Column<Row>[] = [
    { id: 'name', header: 'Person', sort: (r) => r.name, cell: (r) => <span className="font-medium text-fg">{r.name}</span> },
    { id: 'n', header: 'Ratings', align: 'right', width: '7rem', sort: (r) => r.ratings_count, cell: (r) => num(r.ratings_count) },
    { id: 'avg', header: 'Representation', align: 'right', width: '9rem', sort: (r) => r.average_score ?? -1, cell: (r) => (r.average_score == null ? '—' : `${num(r.average_score, { maximumFractionDigits: 1 })} / 5`) },
    { id: 'align', header: 'Agent alignment', align: 'right', width: '9rem', sort: (r) => r.agent_alignment_rate ?? -1, cell: (r) => pctOrDash(r.agent_alignment_rate) },
  ]
  if (org.missing && !org.isPending) {
    return (
      <div>
        <PageHeader title="Insights" />
        <Panel><EmptyState icon={ChartLine} title="Insights are not available">They need the admin or auditor role, and a server that reports decision outcomes.</EmptyState></Panel>
      </div>
    )
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title={d ? `${num(d.hours_returned, { maximumFractionDigits: 1 })} hours returned` : 'Insights'}
        meta={<span>Across {d ? num(d.decisions) : '…'} decisions in this organization, from decision outcomes and representation ratings.</span>}
      />
      {!!org.error && !d && <Panel><ErrorState error={org.error} onRetry={() => org.refetch()} /></Panel>}
      {org.isPending && (
        <SkeletonGroup className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-border lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <div key={i} className="space-y-2 bg-panel p-4"><Skeleton className="h-3 w-24" /><Skeleton className="h-6 w-16" /></div>)}
        </SkeletonGroup>
      )}
      {d && (
        <>
          <Panel className="grid grid-cols-2 gap-px overflow-hidden bg-border lg:grid-cols-4 [&>*]:bg-panel">
            <Stat label="Hours returned this month" value={num(cur?.hours_returned ?? 0, { maximumFractionDigits: 1 })} unit="h"
              delta={prev ? Math.round(((cur?.hours_returned ?? 0) - (prev.hours_returned ?? 0)) * 10) / 10 : null} deltaLabel="h vs last month" />
            <Stat label="Decisions decided" value={num(d.decided)} hint={`of ${num(d.decisions)} · ${num(d.average_iterations ?? 0, { maximumFractionDigits: 1 })} passes on average`} />
            <Stat label="Representation" value={d.average_score == null ? '—' : num(d.average_score, { maximumFractionDigits: 1 })} unit={d.average_score == null ? undefined : '/ 5'} hint={`${num(d.ratings_count)} ratings`} />
            <Stat label="Deciders follow the card" value={pctOrDash(d.decider_alignment_rate)} hint={`${num(d.human_interventions)} human interventions`} />
          </Panel>
          {months.length > 1 && (
            <Panel>
              <PanelHeader title="Hours returned by month" />
              <div className="flex flex-wrap items-end gap-6 px-4 py-4">
                <Sparkline values={months.map((m) => m.hours_returned ?? 0)} width={320} height={56} className="text-fg" label="Hours returned by month" />
                <dl className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
                  {months.slice(-6).map((m) => (
                    <div key={m.month}><dt className="text-xs text-muted">{monthLabel(m.month)}</dt><dd className="font-medium text-fg tabular-nums">{num(m.hours_returned ?? 0, { maximumFractionDigits: 1 })} h</dd></div>
                  ))}
                </dl>
              </div>
            </Panel>
          )}
          <Panel>
            <PanelHeader title="By person" />
            <DataTable caption="Representation by person" columns={cols} rows={d.users} rowKey={(r) => r.user_id} initialSort={{ id: 'name', dir: 'asc' }}
              empty={<EmptyState compact icon={Users} title="No ratings yet">People rate their agent after each decision closes.</EmptyState>} />
          </Panel>
        </>
      )}
    </div>
  )
}
