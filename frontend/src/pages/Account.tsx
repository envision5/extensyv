import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Monitor } from 'lucide-react'
import { api, useMe } from '../api/client'
import {
  Badge, Button, ButtonAnchor, DL, ErrorNote, PageHeader, Panel, Section, SkeletonList, Switch,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { ROLE_TONE, when } from '../lib/format'
import { setDensity, setTheme, useDensity, useTheme, type Theme } from '../lib/theme'
import { useTranslation } from 'react-i18next'
import { LANGUAGES, setLanguage, useLang } from '../i18n'
import { ProviderRow } from '../components/integrations/ProviderRow'
import { MyReservedList } from '../components/reserved/ReservedList'
import { NotificationSettings } from '../components/notifications/Notifications'
import { browser, isMissing, optional } from '../api/client'
import type { ProviderConnection } from '../types'

/** Personal Google / Microsoft connections, for the calendar suggestions and importing files. */
function MyIntegrations() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['my-integrations'], queryFn: api.myIntegrations, ...optional })
  const connect = useMutation({
    mutationFn: (p: 'google' | 'microsoft') => api.connectMine(p, '/account'),
    onSuccess: (r) => browser.go(r.authorize_url),
  })
  const disconnect = useMutation({
    mutationFn: (p: 'google' | 'microsoft') => api.disconnectMine(p),
    onSettled: () => { qc.invalidateQueries({ queryKey: ['my-integrations'] }); qc.invalidateQueries({ queryKey: ['calendar'] }) },
  })
  if (isMissing(q.error)) return null
  return (
    <Section layout="settings" title={t('account.integrations')} description={t('account.integrationsHint')}>
      {q.isPending && <SkeletonList rows={2} />}
      <ErrorNote error={q.error && !isMissing(q.error) ? q.error : null} />
      {q.data && (
        <ul className="divide-y divide-border rounded-md border border-border" data-testid="my-integrations">
          {q.data.map((p: ProviderConnection) => (
            <ProviderRow key={p.provider} p={p} personal busy={(connect.isPending && connect.variables === p.provider) || (disconnect.isPending && disconnect.variables === p.provider)}
              error={connect.variables === p.provider ? connect.error : disconnect.variables === p.provider ? disconnect.error : null}
              onConnect={() => connect.mutate(p.provider as 'google' | 'microsoft')} onDisconnect={() => disconnect.mutate(p.provider as 'google' | 'microsoft')} />
          ))}
        </ul>
      )}
    </Section>
  )
}

export default function Account() {
  const { t } = useTranslation()
  const lang = useLang()
  const me = useMe().data!
  const qc = useQueryClient()
  const theme = useTheme()
  const density = useDensity()
  useBreadcrumbs([{ label: t('account.title') }])
  const sessions = useQuery({ queryKey: ['my-sessions'], queryFn: api.mySessions })
  const revoke = useMutation({
    mutationFn: api.revokeOtherSessions,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['my-sessions'] }),
  })
  const others = (sessions.data ?? []).filter((s) => !s.current).length
  return (
    <div className="max-w-5xl">
      <PageHeader title={t('account.title')} meta={<span>{t('account.lead')}</span>} />
      <Panel className="space-y-8 p-6">
        <Section layout="settings" title={t('account.profile')} description={t('account.profileHint')}>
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

        <Section layout="settings" title={t('account.appearance')} description={t('account.appearanceHint')}>
          <div className="space-y-4">
            <div role="radiogroup" aria-label={t('shell.theme')} className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
              {(['system', 'light', 'dark'] as Theme[]).map((th) => (
                <button
                  key={th} type="button" role="radio" aria-checked={theme === th} onClick={() => setTheme(th)}
                  className={`h-7 rounded-sm px-3 text-sm pointer-coarse:h-11 ${theme === th ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg'}`}
                >
                  {t(`shell.themes.${th}`)}
                </button>
              ))}
            </div>
            <Switch
              label={t('account.compact')} description={t('account.compactHint')} checked={density === 'compact'}
              onCheckedChange={(v) => setDensity(v ? 'compact' : 'comfortable')}
            />
          </div>
        </Section>

        <Section
          layout="settings" title={t('account.sessions')} description={t('account.sessionsHint')}
          action={
            <Button size="sm" onClick={() => revoke.mutate()} loading={revoke.isPending} disabled={others === 0} data-testid="revoke-others">
              {t('account.signOutOthers')}
            </Button>
          }
        >
          <ErrorNote error={sessions.error ?? revoke.error} />
          {revoke.data && <p role="status" className="mb-2 text-base text-fg">{t('account.signedOut', { count: revoke.data.revoked })}</p>}
          {sessions.isPending && <SkeletonList rows={2} />}
          <ul className="divide-y divide-border rounded-md border border-border empty:hidden" data-testid="sessions">
            {sessions.data?.map((s) => (
              <li key={s.id} className="flex items-start gap-3 px-3 py-2.5">
                <Monitor aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-base text-fg">{s.user_agent || t('account.unknownDevice')}</div>
                  <div className="text-sm text-muted tabular-nums">
                    <span className="font-mono text-xs">{s.ip ?? t('account.unknownIp')}</span> · {t('account.sessionLine', { when: when(s.created_at), method: s.method, last: when(s.last_seen_at) })}
                  </div>
                </div>
                {s.current && <Badge tone="success">{t('account.thisSession')}</Badge>}
              </li>
            ))}
          </ul>
        </Section>

        <Section layout="settings" title={t('account.language')} description={t('account.languageHint')}>
          <div role="radiogroup" aria-label={t('account.language')} className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
            {LANGUAGES.map((l) => (
              <button key={l.code} type="button" role="radio" aria-checked={lang === l.code} onClick={() => setLanguage(l.code)} lang={l.code} translate="no" data-testid={`account-lang-${l.code}`}
                className={`h-7 rounded-sm px-3 text-sm pointer-coarse:h-11 ${lang === l.code ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg'}`}>{l.label}</button>
            ))}
          </div>
        </Section>
        <Section layout="settings" title={t('notifications.title')} description={t('notifications.lead')}>
          <NotificationSettings />
        </Section>
        <MyIntegrations />
        <Section layout="settings" title={t('reserved.title')} description={t('reserved.hint')}>
          <MyReservedList />
        </Section>
        <Section layout="settings" title={t('account.data')} description={t('account.dataHint')}>
          <ButtonAnchor href={api.myExportUrl} download data-testid="export-me">
            <Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('account.download')}
          </ButtonAnchor>
        </Section>
      </Panel>
    </div>
  )
}
