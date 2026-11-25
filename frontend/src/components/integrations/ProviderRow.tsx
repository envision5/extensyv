import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Calendar, FolderOpen, KanbanSquare, MessageSquare, Plug, type LucideIcon } from 'lucide-react'
import type { ProviderConnection, ProviderId } from '../../types'
import { Badge, Button, ConfirmButton, Dialog, ErrorNote, Field, Input, RelTime, type ToastTone } from '../ui'
import type { Tone } from '../../lib/format'

/** The environment variables an operator sets before a provider can be connected (backend/app/config.py). */
export const ENV_VARS: Record<ProviderId, string[]> = {
  jira: ['JIRA_CLIENT_ID', 'JIRA_CLIENT_SECRET'],
  linear: ['LINEAR_CLIENT_ID', 'LINEAR_CLIENT_SECRET'],
  asana: ['ASANA_CLIENT_ID', 'ASANA_CLIENT_SECRET'],
  google: ['GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET'],
  microsoft: ['MICROSOFT_CLIENT_ID', 'MICROSOFT_CLIENT_SECRET'],
  slack: ['SLACK_CLIENT_ID', 'SLACK_CLIENT_SECRET', 'SLACK_SIGNING_SECRET'],
  teams: ['TEAMS_APP_ID', 'TEAMS_APP_PASSWORD'],
}
export const PROVIDER_ICON: Record<ProviderId, LucideIcon> = {
  jira: KanbanSquare, linear: KanbanSquare, asana: KanbanSquare, google: Calendar, microsoft: FolderOpen, slack: MessageSquare, teams: MessageSquare,
}

export type ConnState = 'connected' | 'error' | 'available' | 'not_configured'
export function connState(p: ProviderConnection): ConnState {
  if (p.connected) return 'connected'
  if (p.status && p.status !== 'active' && p.status !== 'revoked') return 'error'
  if (!p.configured && p.provider !== 'teams') return 'not_configured'
  return 'available'
}
const STATE_TONE: Record<ConnState, Tone> = { connected: 'success', error: 'danger', available: 'neutral', not_configured: 'warning' }

/** Teams is a bot: the organization names its Entra tenant (and optionally its own app registration). */
function TeamsDialog({ open, onClose, onConnect, busy, error }: {
  open: boolean; onClose: () => void; onConnect: (b: { tenant_id: string; app_id?: string; app_password?: string }) => void; busy: boolean; error: unknown
}) {
  const { t } = useTranslation()
  const [tenant, setTenant] = useState('')
  const [appId, setAppId] = useState('')
  const [pw, setPw] = useState('')
  return (
    <Dialog open={open} onClose={onClose} title={t('integrations.teams.title')} description={t('integrations.teams.body')}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" disabled={!tenant.trim()} loading={busy} data-testid="teams-connect"
          onClick={() => onConnect({ tenant_id: tenant.trim(), app_id: appId.trim() || undefined, app_password: pw || undefined })}>{t('integrations.connect')}</Button>
      </>}>
      <div className="space-y-4">
        <Field label={t('integrations.teams.tenant')} hint={t('integrations.teams.tenantHint')}><Input value={tenant} onChange={(e) => setTenant(e.target.value)} className="font-mono" /></Field>
        <Field label={t('integrations.teams.appId')} optional hint={t('integrations.teams.appIdHint')}><Input value={appId} onChange={(e) => setAppId(e.target.value)} className="font-mono" /></Field>
        <Field label={t('integrations.teams.password')} optional><Input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        <ErrorNote error={error} />
      </div>
    </Dialog>
  )
}

/** One provider: logo-free label with an icon, what it is for, its state, and Connect / Disconnect. */
export function ProviderRow({ p, onConnect, onDisconnect, busy, error, personal }: {
  p: ProviderConnection
  onConnect: (body?: { tenant_id: string; app_id?: string; app_password?: string }) => void
  onDisconnect: () => void
  busy?: boolean; error?: unknown; personal?: boolean
  toast?: (m: string, t?: ToastTone) => void
}) {
  const { t } = useTranslation()
  const [teams, setTeams] = useState(false)
  const state = connState(p)
  const Icon = PROVIDER_ICON[p.provider] ?? Plug
  return (
    <li className="px-4 py-3" data-testid={`provider-${p.provider}`} data-state={state}>
      <div className="flex flex-wrap items-start gap-3 sm:flex-nowrap">
        <span aria-hidden className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-border bg-subtle text-muted">
          <Icon className="h-4 w-4" strokeWidth={1.5} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2">
            <span className="text-base font-medium text-fg" translate="no">{p.label}</span>
            <Badge tone={STATE_TONE[state]} data-testid="provider-state">{t(`integrations.state.${state}`)}</Badge>
          </p>
          <p className="mt-0.5 text-sm text-muted">{p.kinds.map((k) => t(`integrations.kind.${k}`)).join(' · ')}</p>
          {state === 'connected' && (
            <p className="mt-0.5 text-sm text-muted">
              {p.account_label && <span className="text-fg">{p.account_label}</span>}
              {p.connected_at && <> · {t('integrations.since')} <RelTime iso={p.connected_at} /></>}
              {p.scopes.length > 0 && <span className="ml-1 font-mono text-xs text-faint">{p.scopes.slice(0, 3).join(' ')}{p.scopes.length > 3 ? ' …' : ''}</span>}
            </p>
          )}
          {state === 'not_configured' && (
            <p className="mt-1 text-sm text-muted" data-testid="not-configured">
              {t(personal ? 'integrations.notConfiguredPersonal' : 'integrations.notConfigured')}{' '}
              {ENV_VARS[p.provider].map((v, i) => <span key={v}>{i > 0 && ', '}<code className="rounded-sm bg-subtle px-1 font-mono text-xs text-fg">{v}</code></span>)}
            </p>
          )}
          {p.last_error && <p className="mt-1 text-sm text-danger">{p.last_error}</p>}
          <div className="mt-1 empty:hidden"><ErrorNote error={error} /></div>
        </div>
        <div className="flex shrink-0 gap-2 max-sm:basis-full max-sm:pl-11">
          {state === 'connected' ? (
            <ConfirmButton size="sm" variant="danger" title={t('integrations.disconnectTitle', { label: p.label })} body={t(personal ? 'integrations.disconnectBodyPersonal' : 'integrations.disconnectBody')}
              confirmLabel={t('integrations.disconnect')} onConfirm={onDisconnect} disabled={busy} data-testid={`disconnect-${p.provider}`}>
              {t('integrations.disconnect')}
            </ConfirmButton>
          ) : (
            <Button size="sm" variant={state === 'not_configured' ? 'secondary' : 'primary'} disabled={state === 'not_configured' || busy} loading={busy}
              onClick={() => (p.provider === 'teams' ? setTeams(true) : onConnect())} data-testid={`connect-${p.provider}`}>
              {state === 'error' ? t('integrations.reconnect') : t('integrations.connect')}
            </Button>
          )}
        </div>
      </div>
      {p.provider === 'teams' && <TeamsDialog open={teams} onClose={() => setTeams(false)} onConnect={(b) => onConnect(b)} busy={!!busy} error={error} />}
    </li>
  )
}
