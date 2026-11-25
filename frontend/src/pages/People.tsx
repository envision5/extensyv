import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Search, Users } from 'lucide-react'
import { api, isAdminRole, useMe } from '../api/client'
import { Avatar, Badge, ButtonLink, DataTable, EmptyState, Input, PageHeader, Panel, cn, type Column } from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { ROLE_TONE, plural, type Tone } from '../lib/format'
import type { OrgRole } from '../types'

interface Person { id: string; name: string; title: string; email: string | null; roles: string[]; role?: OrgRole; status: string }
const STATUS_TONE: Record<string, Tone> = { active: 'success', invited: 'warning', deactivated: 'neutral' }

/** The organization's directory: everyone who can be invited, each with one advocate agent. */
export default function People() {
  const me = useMe().data!
  const admin = isAdminRole(me.membership.role)
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  useBreadcrumbs([{ label: 'People' }])
  // admins read the member list (role, status); everyone else the directory of active people
  const people = useQuery({
    queryKey: ['people', admin ? 'members' : 'directory'],
    queryFn: async (): Promise<Person[]> => admin
      ? (await api.members()).map((m) => ({ id: m.user_id, name: m.name, title: m.title, email: m.email, roles: m.functional_roles, role: m.role, status: m.status }))
      : (await api.users()).map((u) => ({ id: u.id, name: u.name, title: u.title, email: u.email, roles: u.roles, status: 'active' })),
  })
  const rows = (people.data ?? []).filter((p) => !q || `${p.name} ${p.title} ${p.email ?? ''} ${p.roles.join(' ')}`.toLowerCase().includes(q.toLowerCase()))
  const cols: Column<Person>[] = [
    {
      id: 'name', header: 'Name', sort: (p) => p.name,
      cell: (p) => (
        <span className="flex min-w-0 items-center gap-2.5">
          <Avatar name={p.name || '?'} size="sm" />
          <span className="min-w-0">
            <span className="block truncate font-medium text-fg">{p.name || '—'}{p.id === me.user.id && <span className="ml-1.5 font-normal text-muted">(you)</span>}</span>
            <span className="block truncate text-sm text-muted">{p.email ?? ''}</span>
          </span>
        </span>
      ),
    },
    { id: 'title', header: 'Title', sort: (p) => p.title, hideBelow: 'md', cell: (p) => <span className="text-sm text-fg">{p.title || '—'}</span> },
    {
      id: 'roles', header: 'Roles', hideBelow: 'sm',
      cell: (p) => (
        <span className="flex flex-wrap gap-1">
          {p.role && <Badge tone={ROLE_TONE[p.role]} className="capitalize">{p.role}</Badge>}
          {p.roles.map((r) => <Badge key={r} dot={false}>{r}</Badge>)}
          {!p.role && !p.roles.length && <span className="text-sm text-faint">—</span>}
        </span>
      ),
    },
    {
      id: 'status', header: 'Status', width: '8rem', sort: (p) => p.status,
      cell: (p) => <Badge tone={STATUS_TONE[p.status] ?? 'neutral'} className="capitalize">{p.status}</Badge>,
    },
    { id: 'agent', header: 'Agent', width: '5rem', hideBelow: 'lg', cell: (p) => <Avatar name={p.name || '?'} agent userId={p.id} size="xs" /> },
  ]
  return (
    <div>
      <PageHeader
        title="People"
        meta={people.data && <span>{plural(people.data.length, 'person', 'people')} in {me.org.name} · each has one advocate agent</span>}
        actions={admin && <ButtonLink to="/admin/members">Manage members</ButtonLink>}
      />
      <div className="relative mb-3 w-72 max-w-full">
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2 h-4 w-4 -translate-y-1/2 text-faint" strokeWidth={1.5} />
        <Input
          type="search" aria-label="Filter people" placeholder="Filter by name, title or role…" value={q} className={cn('pl-7')}
          onChange={(e) => setParams(e.target.value ? { q: e.target.value } : {}, { replace: true })}
        />
      </div>
      <Panel>
        <DataTable
          caption="People" columns={cols} rows={people.data ? rows : undefined} rowKey={(p) => p.id}
          loading={people.isPending} error={people.error} onRetry={() => people.refetch()} initialSort={{ id: 'name', dir: 'asc' }}
          empty={<EmptyState compact icon={Users} title={q ? 'Nobody matches' : 'Nobody here yet'}>{q ? 'Try a shorter search.' : 'People join on their first sign-in.'}</EmptyState>}
        />
      </Panel>
    </div>
  )
}
