import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Monitor } from 'lucide-react'
import { api, useMe } from '../api/client'
import {
  Badge, Button, ButtonAnchor, DL, ErrorNote, PageHeader, Panel, Section, SkeletonList, Switch,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { ROLE_TONE, when } from '../lib/format'
import { setDensity, setTheme, useDensity, useTheme, type Theme } from '../lib/theme'

export default function Account() {
  const me = useMe().data!
  const qc = useQueryClient()
  const theme = useTheme()
  const density = useDensity()
  useBreadcrumbs([{ label: 'Account' }])
  const sessions = useQuery({ queryKey: ['my-sessions'], queryFn: api.mySessions })
  const revoke = useMutation({
    mutationFn: api.revokeOtherSessions,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['my-sessions'] }),
  })
  const others = (sessions.data ?? []).filter((s) => !s.current).length
  return (
    <div className="max-w-5xl">
      <PageHeader title="Account" meta={<span>Who Meenoe knows you as, where you are signed in, and your data.</span>} />
      <Panel className="space-y-8 p-6">
        <Section layout="settings" title="Profile" description="Your name and email come from your identity provider.">
          <DL items={[
            ['Name', <span key="n" className="font-medium" data-testid="account-name">{me.user.name}</span>],
            ['Email', me.user.email ?? '—'],
            ['Title', me.user.title || '—'],
            ['Organization', me.org.name],
            ['Role', <Badge key="r" tone={ROLE_TONE[me.membership.role]} className="capitalize">{me.membership.role}</Badge>],
            ['Functional roles', me.membership.functional_roles.length
              ? <span key="f" className="flex flex-wrap gap-1.5">{me.membership.functional_roles.map((r) => <Badge key={r} dot={false}>{r}</Badge>)}</span>
              : '—'],
          ]} />
        </Section>

        <Section layout="settings" title="Appearance" description="Stored in this browser.">
          <div className="space-y-4">
            <div role="radiogroup" aria-label="Theme" className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
              {(['system', 'light', 'dark'] as Theme[]).map((t) => (
                <button
                  key={t} type="button" role="radio" aria-checked={theme === t} onClick={() => setTheme(t)}
                  className={`h-7 rounded-sm px-3 text-sm capitalize pointer-coarse:h-11 ${theme === t ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg'}`}
                >
                  {t}
                </button>
              ))}
            </div>
            <Switch
              label="Compact density" description="32px table rows instead of 40px." checked={density === 'compact'}
              onCheckedChange={(v) => setDensity(v ? 'compact' : 'comfortable')}
            />
          </div>
        </Section>

        <Section
          layout="settings" title="Active sessions" description="Every browser where you are signed in."
          action={
            <Button size="sm" onClick={() => revoke.mutate()} loading={revoke.isPending} disabled={others === 0} data-testid="revoke-others">
              Sign out other sessions
            </Button>
          }
        >
          <ErrorNote error={sessions.error ?? revoke.error} />
          {revoke.data && <p role="status" className="mb-2 text-base text-fg">Signed out {revoke.data.revoked} other session{revoke.data.revoked === 1 ? '' : 's'}.</p>}
          {sessions.isPending && <SkeletonList rows={2} />}
          <ul className="divide-y divide-border rounded-md border border-border empty:hidden" data-testid="sessions">
            {sessions.data?.map((s) => (
              <li key={s.id} className="flex items-start gap-3 px-3 py-2.5">
                <Monitor aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-base text-fg">{s.user_agent || 'Unknown device'}</div>
                  <div className="text-sm text-muted tabular-nums">
                    <span className="font-mono text-xs">{s.ip ?? 'unknown IP'}</span> · signed in {when(s.created_at)} via {s.method} · last active {when(s.last_seen_at)}
                  </div>
                </div>
                {s.current && <Badge tone="success">This session</Badge>}
              </li>
            ))}
          </ul>
        </Section>

        <Section layout="settings" title="Your data" description="A copy of the personal data Meenoe holds about you, as JSON.">
          <ButtonAnchor href={api.myExportUrl} download data-testid="export-me">
            <Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />Download my data
          </ButtonAnchor>
        </Section>
      </Panel>
    </div>
  )
}
