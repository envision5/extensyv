import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, useMe } from '../api/client'
import { Badge, Button, ErrorNote, Panel, buttonClass } from '../components/ui'
import { ROLE_TONE, when } from '../lib/format'

export default function Account() {
  const me = useMe().data!
  const qc = useQueryClient()
  const sessions = useQuery({ queryKey: ['my-sessions'], queryFn: api.mySessions })
  const revoke = useMutation({
    mutationFn: api.revokeOtherSessions,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['my-sessions'] }),
  })
  const others = (sessions.data ?? []).filter((s) => !s.current).length
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Account</h1>

      <Panel title="Profile">
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-slate-500">Name</dt><dd className="font-medium" data-testid="account-name">{me.user.name}</dd></div>
          <div><dt className="text-xs text-slate-500">Email</dt><dd>{me.user.email ?? '—'}</dd></div>
          <div><dt className="text-xs text-slate-500">Title</dt><dd>{me.user.title || '—'}</dd></div>
          <div><dt className="text-xs text-slate-500">Organization</dt><dd>{me.org.name}</dd></div>
          <div><dt className="text-xs text-slate-500">Role</dt><dd><Badge tone={ROLE_TONE[me.membership.role]}>{me.membership.role}</Badge></dd></div>
          <div>
            <dt className="text-xs text-slate-500">Functional roles</dt>
            <dd className="flex flex-wrap gap-1">
              {me.membership.functional_roles.length ? me.membership.functional_roles.map((r) => <Badge key={r}>{r}</Badge>) : '—'}
            </dd>
          </div>
        </dl>
        <p className="mt-3 text-xs text-slate-400">Your name and email come from your identity provider.</p>
      </Panel>

      <Panel
        title="Active sessions"
        action={
          <Button size="sm" onClick={() => revoke.mutate()} disabled={revoke.isPending || others === 0} data-testid="revoke-others">
            Sign out other sessions
          </Button>
        }
      >
        <ErrorNote error={sessions.error ?? revoke.error} />
        {revoke.data && <p role="status" className="mb-2 text-sm text-slate-600">Signed out {revoke.data.revoked} other session{revoke.data.revoked === 1 ? '' : 's'}.</p>}
        <ul className="divide-y divide-slate-100" data-testid="sessions">
          {sessions.data?.map((s) => (
            <li key={s.id} className="flex items-start justify-between gap-3 py-2 text-sm">
              <div className="min-w-0">
                <div className="truncate text-slate-800">{s.user_agent || 'Unknown device'}</div>
                <div className="text-xs text-slate-500">
                  {s.ip ?? 'unknown IP'} · signed in {when(s.created_at)} via {s.method} · last active {when(s.last_seen_at)}
                </div>
              </div>
              {s.current && <Badge tone="green">This session</Badge>}
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Your data">
        <p className="mb-3 text-sm text-slate-500">A copy of the personal data Meenoe holds about you, as JSON.</p>
        <a href={api.myExportUrl} download className={buttonClass()} data-testid="export-me">Download my data</a>
      </Panel>
    </div>
  )
}
