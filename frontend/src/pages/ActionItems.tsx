import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { CircleCheck, ListTodo } from 'lucide-react'
import { api } from '../api/client'
import { useMyActionItems } from '../api/queries'
import {
  Badge, Button, DataTable, EmptyState, PageHeader, Panel, RelTime, UrlTabs, cn, useToast, type Column,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { plural, type Tone } from '../lib/format'
import type { ActionItem } from '../types'

const STATUS: Record<ActionItem['status'], { label: string; tone: Tone }> = {
  open: { label: 'Open', tone: 'neutral' }, in_progress: { label: 'In progress', tone: 'info' },
  done: { label: 'Done', tone: 'success' }, cancelled: { label: 'Cancelled', tone: 'neutral' },
}

function DoneButton({ a }: { a: ActionItem }) {
  const qc = useQueryClient()
  const toast = useToast()
  const done = useMutation({
    mutationFn: () => api.updateActionItem(a.id, { status: 'done' }),
    onSuccess: () => toast(`Done: ${a.title}`, 'success'),
    onError: (e) => toast((e as Error).message, 'danger'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['action-items'] }),
  })
  if (a.status === 'done' || a.status === 'cancelled') return null
  return <Button size="sm" variant="ghost" loading={done.isPending} onClick={() => done.mutate()}><CircleCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />Done</Button>
}

/** What came out of the Meenoes and is mine to do. */
export default function ActionItems() {
  const nav = useNavigate()
  const items = useMyActionItems(undefined)
  useBreadcrumbs([{ label: 'Action items' }])
  const all = items.data ?? []
  const open = all.filter((a) => a.status === 'open' || a.status === 'in_progress')
  const overdue = open.filter((a) => a.due_date && new Date(a.due_date).getTime() < Date.now())
  const closed = all.filter((a) => a.status === 'done' || a.status === 'cancelled')
  const cols: Column<ActionItem>[] = [
    {
      id: 'title', header: 'Action', sort: (a) => a.title,
      cell: (a) => (
        <div className="min-w-0">
          <span className="block truncate font-medium text-fg">{a.title}{a.proposed && <Badge className="ml-2" dot={false}>Proposed</Badge>}</span>
          {a.meenoe_title && <Link to={`/meenoes/${a.meenoe_id}`} className="block truncate text-sm text-muted hover:text-fg">{a.meenoe_title}</Link>}
        </div>
      ),
    },
    { id: 'status', header: 'Status', width: '8rem', sort: (a) => a.status, cell: (a) => <Badge tone={STATUS[a.status].tone}>{STATUS[a.status].label}</Badge> },
    {
      id: 'due', header: 'Due', width: '8rem', align: 'right', sort: (a) => a.due_date ?? '9999',
      cell: (a) => {
        const late = a.due_date && new Date(a.due_date).getTime() < Date.now() && a.status !== 'done'
        return a.due_date ? <span className={cn('text-sm', late ? 'font-medium text-fg' : 'text-muted')}>{late && 'Overdue · '}<RelTime iso={a.due_date} /></span> : <span className="text-sm text-faint">—</span>
      },
    },
    { id: 'act', header: <span className="sr-only">Actions</span>, width: '6rem', align: 'right', cell: (a) => <DoneButton a={a} /> },
  ]
  if (items.missing) {
    return (
      <div>
        <PageHeader title="Action items" />
        <Panel><EmptyState icon={ListTodo} title="Action items are not available on this server yet">They appear here once the server reports follow-ups from closed decisions.</EmptyState></Panel>
      </div>
    )
  }
  return (
    <div>
      <PageHeader
        title={items.data ? (overdue.length ? `${plural(overdue.length, 'action')} overdue` : `${plural(open.length, 'open action')}`) : 'Action items'}
        meta={<span>Follow-ups assigned to you from decided Meenoes.</span>}
      />
      <UrlTabs
        label="Filter actions" defaultValue="open"
        items={[{ value: 'open', label: 'Open', count: open.length }, { value: 'done', label: 'Done', count: closed.length }, { value: 'all', label: 'All', count: all.length }]}
      >
        {(tab) => (
          <Panel className="mt-4">
            <DataTable
              caption="Action items" columns={cols} rows={items.data ? (tab === 'open' ? open : tab === 'done' ? closed : all) : undefined}
              rowKey={(a) => a.id} onOpen={(a) => nav(`/meenoes/${a.meenoe_id}`)} loading={items.isPending} error={items.error} onRetry={() => items.refetch()}
              initialSort={{ id: 'due', dir: 'asc' }}
              empty={<EmptyState compact icon={ListTodo} title={tab === 'open' ? 'Nothing to do' : 'Nothing here yet'}>Action items are created when a decision closes with follow-ups for you.</EmptyState>}
            />
          </Panel>
        )}
      </UrlTabs>
    </div>
  )
}
