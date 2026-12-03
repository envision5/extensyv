import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { Plug, Workflow } from 'lucide-react'
import { api, browser, isMissing, optional } from '../../api/client'
import { ProviderRow } from '../../components/integrations/ProviderRow'
import {
  Badge, Button, Checkbox, DataTable, EmptyState, ErrorNote, ErrorState, Field, Input, Notice, RelTime, Section, Select, SkeletonList,
  useToast, type Column,
} from '../../components/ui'
import type { Tone } from '../../lib/format'
import type { IntegrationJob, IntegrationSettings, IntegrationSettingsInput, ProviderId } from '../../types'
import { CopyButton } from './Sso'
import Webhooks from './Webhooks'

const RETURN_TO = '/admin/integrations'
const TRACKER_FIELDS: Record<'jira' | 'linear' | 'asana', string[]> = {
  jira: ['project_key', 'issue_type'], linear: ['team_id'], asana: ['project_gid'],
}
const JOB_TONE: Record<IntegrationJob['status'], Tone> = { queued: 'warning', running: 'info', done: 'success', failed: 'danger', skipped: 'neutral' }

/** After an OAuth round trip the callback lands here with ?integration=&status=&message=. */
function CallbackNotice() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const provider = params.get('integration')
  const status = params.get('status')
  if (!provider || !status) return null
  const clear = () => { const n = new URLSearchParams(params); ['integration', 'status', 'message'].forEach((k) => n.delete(k)); setParams(n, { replace: true }) }
  return (
    <Notice tone={status === 'connected' ? 'success' : 'danger'} role="status" className="mb-6" action={<Button size="sm" variant="ghost" onClick={clear}>{t('common.dismiss')}</Button>}>
      {status === 'connected' ? t('integrations.callback.connected', { provider }) : t('integrations.callback.failed', { provider, message: params.get('message') ?? '' })}
    </Notice>
  )
}

function SettingsForm({ s, connected }: { s: IntegrationSettings; connected: Set<string> }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [tracker, setTracker] = useState(s.tracker_provider ?? '')
  const [target, setTarget] = useState<Record<string, string>>(s.tracker_target ?? {})
  const [calendar, setCalendar] = useState(s.calendar_provider ?? '')
  const [files, setFiles] = useState<('google' | 'microsoft')[]>(s.files_providers ?? [])
  const [tz, setTz] = useState(s.timezone ?? '')
  const [secret, setSecret] = useState('')
  const zones = useMemo(() => {
    try { return (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.('timeZone') ?? [] } catch { return [] }
  }, [])
  const save = useMutation({
    mutationFn: () => {
      const b: IntegrationSettingsInput = {
        tracker_provider: (tracker || null) as IntegrationSettingsInput['tracker_provider'],
        tracker_target: tracker ? Object.fromEntries(TRACKER_FIELDS[tracker as 'jira'].map((k) => [k, (target[k] ?? '').trim()]).filter(([, v]) => v)) : null,
        calendar_provider: (calendar || null) as IntegrationSettingsInput['calendar_provider'],
        files_providers: files, timezone: tz.trim() || null,
      }
      if (secret) b.webhook_secret = secret
      return api.saveIntegrationSettings(b)
    },
    onSuccess: () => { setSecret(''); toast(t('integrations.settings.saved'), 'success'); qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
  return (
    <form className="max-w-xl space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate() }} data-testid="integration-settings">
      <div className="space-y-3">
        <Field label={t('integrations.settings.tracker')} hint={t('integrations.settings.trackerHint')}>
          <Select value={tracker} onChange={(e) => setTracker(e.target.value as typeof tracker)} data-testid="tracker-provider">
            <option value="">{t('integrations.settings.none')}</option>
            {(['jira', 'linear', 'asana'] as const).map((p) => <option key={p} value={p} disabled={!connected.has(p) && s.tracker_provider !== p}>{t(`integrations.label.${p}`)}{!connected.has(p) ? ` (${t('integrations.state.available').toLowerCase()})` : ''}</option>)}
          </Select>
        </Field>
        {tracker && (
          <div className="grid gap-3 sm:grid-cols-2">
            {TRACKER_FIELDS[tracker as 'jira'].map((k) => (
              <Field key={k} label={t(`integrations.settings.target.${k}`)} optional={k === 'issue_type'}>
                <Input value={target[k] ?? ''} onChange={(e) => setTarget({ ...target, [k]: e.target.value })} className="font-mono" placeholder={k === 'issue_type' ? 'Task' : ''} />
              </Field>
            ))}
          </div>
        )}
      </div>
      <Field label={t('integrations.settings.calendar')} hint={t('integrations.settings.calendarHint')}>
        <Select value={calendar} onChange={(e) => setCalendar(e.target.value as typeof calendar)}>
          <option value="">{t('integrations.settings.none')}</option>
          <option value="google">{t('integrations.label.google')}</option>
          <option value="microsoft">{t('integrations.label.microsoft')}</option>
        </Select>
      </Field>
      <fieldset>
        <legend className="mb-1 text-sm font-medium text-fg">{t('integrations.settings.files')}</legend>
        <p className="mb-1 text-sm text-muted">{t('integrations.settings.filesHint')}</p>
        {(['google', 'microsoft'] as const).map((p) => (
          <Checkbox key={p} label={t(`integrations.label.${p}`)} checked={files.includes(p)} onChange={(e) => setFiles(e.target.checked ? [...files, p] : files.filter((x) => x !== p))} />
        ))}
      </fieldset>
      <Field label={t('integrations.settings.timezone')} hint={t('integrations.settings.timezoneHint')}>
        <Input value={tz} onChange={(e) => setTz(e.target.value)} list="tz-list" placeholder="Europe/Madrid" className="max-w-xs" />
      </Field>
      <datalist id="tz-list">{zones.map((z) => <option key={z} value={z} />)}</datalist>
      <Field label={t('integrations.settings.secret')} hint={s.webhook_secret_set ? t('integrations.settings.secretSet') : t('integrations.settings.secretHint')}>
        <Input type="password" autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} className="max-w-xs" placeholder={s.webhook_secret_set ? '••••••••' : ''} />
      </Field>
      <ErrorNote error={save.error} />
      <Button type="submit" variant="primary" loading={save.isPending} data-testid="save-integration-settings">{t('common.save')}</Button>
    </form>
  )
}

function Endpoints({ e, trackerUrl }: { e: Record<string, string>; trackerUrl: string | null }) {
  const { t } = useTranslation()
  const rows: [string, string][] = [
    ['oauth_redirect_uri', e.oauth_redirect_uri], ['slack_interactivity_url', e.slack_interactivity_url],
    ['teams_messaging_endpoint', e.teams_messaging_endpoint], ['tracker_webhook_url', trackerUrl ?? e.tracker_webhook_url],
  ]
  return (
    <ul className="divide-y divide-border rounded-md border border-border" data-testid="endpoints">
      {rows.map(([k, v]) => (
        <li key={k} className="flex flex-wrap items-center gap-3 px-3 py-2.5">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-fg">{t(`integrations.endpoints.${k}`)}</p>
            <code className="block truncate font-mono text-xs text-muted" title={v}>{v}</code>
          </div>
          <CopyButton value={v} />
        </li>
      ))}
    </ul>
  )
}

function Jobs() {
  const { t } = useTranslation()
  const [params, setParams] = useSearchParams()
  const status = params.get('jobs') ?? ''
  const jobs = useQuery({ queryKey: ['integration-jobs', status], queryFn: () => api.integrationJobs(status || undefined), refetchInterval: 10_000 })
  const cols: Column<IntegrationJob>[] = [
    { id: 'kind', header: t('integrations.jobs.kind'), sort: (j) => j.kind, cell: (j) => <span className="min-w-0"><span className="block font-mono text-sm text-fg">{j.kind}</span><span className="block text-xs text-muted" translate="no">{j.provider}</span></span> },
    { id: 'status', header: t('integrations.jobs.status'), width: '8rem', sort: (j) => j.status, cell: (j) => <Badge tone={JOB_TONE[j.status]}>{t(`integrations.jobs.state.${j.status}`)}</Badge> },
    { id: 'attempts', header: t('integrations.jobs.attempts'), width: '6rem', align: 'right', hideBelow: 'sm', sort: (j) => j.attempts, cell: (j) => j.attempts },
    { id: 'error', header: t('integrations.jobs.error'), hideBelow: 'md', cell: (j) => <span className="line-clamp-2 text-sm text-danger">{j.last_error ?? ''}</span> },
    { id: 'at', header: t('integrations.jobs.created'), width: '8rem', align: 'right', sort: (j) => j.created_at, cell: (j) => <RelTime iso={j.created_at} className="text-sm text-muted" /> },
  ]
  return (
    <div>
      <div className="mb-2 flex justify-end">
        <Select aria-label={t('integrations.jobs.filter')} value={status} className="w-40" onChange={(e) => { const n = new URLSearchParams(params); if (e.target.value) n.set('jobs', e.target.value); else n.delete('jobs'); setParams(n, { replace: true }) }}>
          <option value="">{t('integrations.jobs.all')}</option>
          {(['queued', 'running', 'done', 'failed', 'skipped'] as const).map((s) => <option key={s} value={s}>{t(`integrations.jobs.state.${s}`)}</option>)}
        </Select>
      </div>
      <div className="rounded-md border border-border">
        <DataTable caption={t('integrations.jobs.caption')} columns={cols} rows={jobs.data} rowKey={(j) => j.id} loading={jobs.isPending} error={jobs.error} onRetry={() => jobs.refetch()}
          initialSort={{ id: 'at', dir: 'desc' }}
          empty={<EmptyState compact icon={Workflow} title={t('integrations.jobs.empty')}>{t('integrations.jobs.emptyBody')}</EmptyState>} />
      </div>
    </div>
  )
}

/** Organization integrations: trackers, calendars and files, chat; settings; endpoints to register; sync jobs. */
export default function Integrations() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['integrations'], queryFn: api.integrations, ...optional })
  const [busy, setBusy] = useState<ProviderId | null>(null)
  const [errors, setErrors] = useState<Partial<Record<ProviderId, unknown>>>({})
  useEffect(() => { document.title = `${t('integrations.title')} · Extensyv` }, [t])
  const connect = useMutation({
    mutationFn: ({ p, body }: { p: ProviderId; body?: { tenant_id: string; app_id?: string; app_password?: string } }) =>
      api.connectIntegration(p, { return_to: RETURN_TO, ...(body ?? {}) }),
    onMutate: ({ p }) => { setBusy(p); setErrors((e) => ({ ...e, [p]: undefined })) },
    onSuccess: (r) => { if (r.authorize_url) browser.go(r.authorize_url); else qc.invalidateQueries({ queryKey: ['integrations'] }) },
    onError: (e, { p }) => setErrors((x) => ({ ...x, [p]: e })),
    onSettled: (r) => { if (!r?.authorize_url) setBusy(null) },
  })
  const disconnect = useMutation({
    mutationFn: (p: ProviderId) => api.disconnectIntegration(p),
    onMutate: (p) => setBusy(p),
    onError: (e, p) => setErrors((x) => ({ ...x, [p]: e })),
    onSettled: () => { setBusy(null); qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
  const connected = new Set((q.data?.providers ?? []).filter((p) => p.connected).map((p) => p.provider as string))
  return (
    <div className="space-y-10">
      <CallbackNotice />
      <Section layout="settings" title={t('integrations.connections')} description={t('integrations.connectionsHint')}>
        {q.isPending && <SkeletonList rows={4} />}
        {isMissing(q.error)
          ? <EmptyState compact icon={Plug} title={t('integrations.missing')} />
          : q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : null}
        {q.data && (
          <ul className="divide-y divide-border rounded-md border border-border" data-testid="providers">
            {q.data.providers.map((p) => (
              <ProviderRow key={p.provider} p={p} busy={busy === p.provider} error={errors[p.provider]}
                onConnect={(body) => connect.mutate({ p: p.provider, body })} onDisconnect={() => disconnect.mutate(p.provider)} />
            ))}
          </ul>
        )}
      </Section>
      {q.data && (
        <>
          <Section layout="settings" title={t('integrations.settings.title')} description={t('integrations.settings.description')}>
            <SettingsForm s={q.data.settings} connected={connected} />
          </Section>
          <Section layout="settings" title={t('integrations.endpoints.title')} description={t('integrations.endpoints.description')}>
            <Endpoints e={q.data.endpoints} trackerUrl={q.data.settings.tracker_webhook_url} />
          </Section>
          <Section layout="settings" title={t('integrations.jobs.title')} description={t('integrations.jobs.description')}>
            <Jobs />
          </Section>
        </>
      )}
      <div className="border-t border-border pt-8"><Webhooks /></div>
    </div>
  )
}
