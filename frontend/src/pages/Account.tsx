import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { api, useMe } from '../api/client'
import { Badge, Button, ErrorNote, PageHeader, Section, buttonClass } from '../components/ui'
import { ROLE_TONE, when } from '../lib/format'

function Item({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-x-6 gap-y-1 py-2 sm:grid-cols-[10rem_minmax(0,1fr)]">
      <dt className="text-micro font-semibold uppercase tracking-[0.06em] text-muted sm:pt-1">{k}</dt>
      <dd className="text-body text-ink">{children}</dd>
    </div>
  )
}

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
    <div className="mx-auto max-w-3xl">
      <PageHeader eyebrow={me.org.name} title="Account" lead="Who Meenoe knows you as, where you are signed in, and your data." />
      <div className="space-y-12">
        <Section title="Profile" description="Your name and email come from your identity provider.">
          <dl className="divide-y divide-rule border-y border-rule">
            <Item k="Name"><span className="font-medium" data-testid="account-name">{me.user.name}</span></Item>
            <Item k="Email">{me.user.email ?? '—'}</Item>
            <Item k="Title">{me.user.title || '—'}</Item>
            <Item k="Organization">{me.org.name}</Item>
            <Item k="Role"><Badge tone={ROLE_TONE[me.membership.role]}>{me.membership.role}</Badge></Item>
            <Item k="Functional roles">
              {me.membership.functional_roles.length
                ? <span className="flex flex-wrap gap-4">{me.membership.functional_roles.map((r) => <Badge key={r} dot={false} tone="ink">{r}</Badge>)}</span>
                : '—'}
            </Item>
          </dl>
        </Section>

        <Section
          title="Active sessions"
          description="Every browser where you are signed in."
          action={
            <Button size="sm" onClick={() => revoke.mutate()} disabled={revoke.isPending || others === 0} data-testid="revoke-others">
              Sign out other sessions
            </Button>
          }
        >
          <ErrorNote error={sessions.error ?? revoke.error} />
          {revoke.data && <p role="status" className="mb-2 text-body text-ink">Signed out {revoke.data.revoked} other session{revoke.data.revoked === 1 ? '' : 's'}.</p>}
          <ul className="divide-y divide-rule border-y border-rule" data-testid="sessions">
            {sessions.data?.map((s) => (
              <li key={s.id} className="flex items-start justify-between gap-4 py-2">
                <div className="min-w-0">
                  <div className="truncate text-body text-ink">{s.user_agent || 'Unknown device'}</div>
                  <div className="text-caption text-muted tabular-nums">
                    <span className="font-mono text-micro">{s.ip ?? 'unknown IP'}</span> · signed in {when(s.created_at)} via {s.method} · last active {when(s.last_seen_at)}
                  </div>
                </div>
                {s.current && <Badge tone="approve">This session</Badge>}
              </li>
            ))}
          </ul>
        </Section>

        <Section title="Your data" description="A copy of the personal data Meenoe holds about you, as JSON.">
          <a href={api.myExportUrl} download className={buttonClass()} data-testid="export-me">
            <Download aria-hidden className="h-4 w-4" strokeWidth={1.75} />Download my data
          </a>
        </Section>
      </div>
    </div>
  )
}