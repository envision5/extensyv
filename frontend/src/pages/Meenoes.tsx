import { useMemo } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { LayoutList, Plus, Search, X } from 'lucide-react'
import { canCreateRole, useMe } from '../api/client'
import { useMeenoes, usePendingCards } from '../api/queries'
import {
  AvatarStack, Badge, ButtonLink, DataTable, EmptyState, IconButton, Input, PageHeader, Panel, Progress, UrlTabs, cn,
  type Column,
} from '../components/ui'
import { Tooltip } from '../components/ui/overlay'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { MEENOE_STATUS_LABEL, formatLabel, fullDate, meenoeTone, plural } from '../lib/format'
import { decidedCount, nextStep, whenLabel } from '../lib/meenoe'
import type { Meenoe } from '../types'

type TabKey = 'needs' | 'active' | 'setup' | 'closed' | 'all'

/** Every Meenoe I take part in, as a table: tabs and the search filter live in the URL. */
export default function Meenoes() {
  const me = useMe().data!
  const nav = useNavigate()
  const meenoes = useMeenoes()
  const cards = usePendingCards()
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  useBreadcrumbs([{ label: 'Meenoes' }])
  const userId = me.user.id
  const pending = cards.data ?? []

  const groups = useMemo(() => {
    const all = meenoes.data ?? []
    const match = (m: Meenoe) => !q || `${m.title} ${m.objective}`.toLowerCase().includes(q.toLowerCase())
    const filtered = all.filter(match)
    return {
      needs: filtered.filter((m) => nextStep(m, userId, pending).needsMe),
      active: filtered.filter((m) => m.status === 'running' || m.status === 'locked'),
      setup: filtered.filter((m) => m.status === 'setup'),
      closed: filtered.filter((m) => m.status === 'closed'),
      all: filtered,
    } satisfies Record<TabKey, Meenoe[]>
  }, [meenoes.data, q, userId, pending])

  const setQ = (v: string) => {
    const next = new URLSearchParams(params)
    if (v) next.set('q', v)
    else next.delete('q')
    setParams(next, { replace: true })
  }

  const columns: Column<Meenoe>[] = [
    {
      id: 'title', header: 'Title', sort: (m) => m.title.toLowerCase(), skeleton: '70%',
      cell: (m) => (
        <div className="min-w-0 py-0.5">
          <Link to={`/meenoes/${m.id}`} className="block truncate font-medium text-fg hover:underline">{m.title}</Link>
          {m.objective && <span className="block truncate text-sm text-muted">{m.objective}</span>}
        </div>
      ),
    },
    { id: 'format', header: 'Format', width: '7.5rem', hideBelow: 'xl', sort: (m) => m.format ?? 'decision', cell: (m) => <span className="text-sm text-muted">{formatLabel(m.format)}</span> },
    { id: 'status', header: 'Status', width: '7rem', sort: (m) => m.status, cell: (m) => <Badge tone={meenoeTone[m.status]}>{MEENOE_STATUS_LABEL[m.status]}</Badge> },
    {
      id: 'progress', header: 'Decided', width: '9rem', hideBelow: 'lg', sort: (m) => (m.decision_summaries.length ? decidedCount(m) / m.decision_summaries.length : 0),
      cell: (m) => <Progress value={decidedCount(m)} total={m.decision_summaries.length} />,
    },
    {
      id: 'next', header: 'Next step for you', width: '13rem', hideBelow: 'md',
      cell: (m) => {
        const s = nextStep(m, userId, pending)
        return (
          <span className={cn('flex min-w-0 items-center gap-1.5 text-sm', s.needsMe ? 'font-medium text-fg' : 'text-muted')}>
            {s.needsMe && <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-warning" />}
            <span className="truncate">{s.text}</span>
          </span>
        )
      },
    },
    {
      id: 'people', header: 'Participants', width: '8rem', hideBelow: 'lg',
      cell: (m) => <AvatarStack people={m.participants.map((p) => ({ id: p.user_id, name: p.name }))} />,
    },
    {
      id: 'when', header: 'When', width: '8rem', align: 'right', sort: (m) => m.start_time, hideBelow: 'sm',
      cell: (m) => <Tooltip content={fullDate(m.start_time)}><time dateTime={m.start_time} className="whitespace-nowrap text-sm text-muted">{whenLabel(m).text}</time></Tooltip>,
    },
  ]

  const canCreate = canCreateRole(me.membership.role)
  const emptyFor = (tab: string) => {
    if (q) return <EmptyState compact icon={Search} title={`No Meenoe matches “${q}”`} action={<ButtonLink size="sm" to="/meenoes">Clear the search</ButtonLink>}>Search looks at titles and objectives.</EmptyState>
    if (tab === 'needs') return <EmptyState compact icon={LayoutList} title="Nothing waits on you">Meenoes appear here when a card, a mandate or a start needs you.</EmptyState>
    return (
      <EmptyState
        compact icon={LayoutList} title={tab === 'all' ? 'No Meenoes yet' : `No ${tab} Meenoes`}
        action={canCreate && <ButtonLink to="/meenoes/new" variant="primary" size="sm"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />New Meenoe</ButtonLink>}
      >
        Each Meenoe replaces a meeting: agents argue the mandates, you decide on one card.
      </EmptyState>
    )
  }

  return (
    <div>
      <PageHeader
        title="Meenoes"
        meta={meenoes.data && <span>{plural(meenoes.data.length, 'Meenoe')} · {plural(groups.needs.length, 'needs', 'need')} you</span>}
      />
      <UrlTabs
        label="Filter Meenoes" defaultValue={groups.needs.length || !meenoes.data ? 'needs' : 'all'}
        items={[
          { value: 'needs', label: 'Needs me', count: groups.needs.length, testid: 'tab-needs' },
          { value: 'active', label: 'Active', count: groups.active.length, testid: 'tab-active' },
          { value: 'setup', label: 'Setup', count: groups.setup.length, testid: 'tab-setup' },
          { value: 'closed', label: 'Closed', count: groups.closed.length, testid: 'tab-closed' },
          { value: 'all', label: 'All', count: groups.all.length, testid: 'tab-all' },
        ]}
        actions={
          <div className="relative w-56 max-sm:w-40">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2 h-4 w-4 -translate-y-1/2 text-faint" strokeWidth={1.5} />
            <Input
              type="search" aria-label="Filter by title" placeholder="Filter by title…" value={q} onChange={(e) => setQ(e.target.value)}
              className="h-7 pl-7 text-sm" data-testid="meenoes-filter"
            />
            {q && (
              <IconButton size="sm" aria-label="Clear filter" className="absolute top-0 right-0 h-7 w-7" onClick={() => setQ('')}>
                <X aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />
              </IconButton>
            )}
          </div>
        }
      >
        {(tab) => (
          <Panel className="mt-4">
            <DataTable
              caption="Meenoes" columns={columns} rows={meenoes.data ? groups[tab as TabKey] : undefined}
              rowKey={(m) => m.id} rowTestId="meenoe-item" onOpen={(m) => nav(`/meenoes/${m.id}`)}
              loading={meenoes.isPending} error={meenoes.error} onRetry={() => meenoes.refetch()} empty={emptyFor(tab)}
              initialSort={{ id: 'when', dir: 'desc' }}
            />
          </Panel>
        )}
      </UrlTabs>
    </div>
  )
}
