import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import i18n from '../../i18n'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ConfirmButton, ErrorNote, Field, Input, Loading, Notice, Section, Select, TABLE, TBODY, TH, THEAD } from '../../components/ui'
import { when, type Tone } from '../../lib/format'
import type { NewWebhook, Webhook, WebhookDelivery, WebhookKind } from '../../types'
import { CopyButton } from './Sso'

/** Labels and help live under admin.webhooks.kind / kindShort / help. */
const KINDS: { value: WebhookKind; placeholder: string }[] = [
  { value: 'slack', placeholder: 'https://hooks.slack.com/services/…' },
  { value: 'teams', placeholder: 'https://….logic.azure.com/…' },
  { value: 'generic', placeholder: 'https://example.com/extensyv-hook' },
]
const kindLabel = (k: WebhookKind) => i18n.t(`admin.webhooks.kindShort.${k}`)
const eventLabel = (e: string) => i18n.t(`admin.webhooks.event.${e}`, { defaultValue: e })
const statusLabel = (st: string) => i18n.t(`admin.webhooks.status.${st}`, { defaultValue: st })

const STATUS_TONE: Record<string, Tone> = { sent: 'success', failed: 'danger', queued: 'warning', sending: 'info' }

function Deliveries({ id }: { id: string }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['webhook-deliveries', id], queryFn: () => api.webhookDeliveries(id) })
  if (q.error) return <ErrorNote error={q.error} />
  if (!q.data) return <Loading />
  if (q.data.length === 0) return <p className="text-sm text-muted">{t('admin.webhooks.noDeliveries')}</p>
  return (
    <table className={`${TABLE} text-sm`} data-testid={`webhook-deliveries-${id}`}>
      <thead className={THEAD}>
        <tr><th className={TH}>{t('admin.webhooks.col.event')}</th><th className={TH}>{t('admin.webhooks.col.status')}</th><th className={TH}>{t('admin.webhooks.col.attempts')}</th><th className={TH}>{t('admin.webhooks.col.queued')}</th><th className={TH}>{t('admin.webhooks.col.sent')}</th><th className={TH}>{t('admin.webhooks.col.lastError')}</th></tr>
      </thead>
      <tbody className={TBODY}>
        {q.data.map((d: WebhookDelivery) => (
          <tr key={d.id}>
            <td className="py-2 pr-4">{d.event === 'test' ? t('admin.webhooks.test') : eventLabel(d.event)}</td>
            <td className="py-2 pr-4"><Badge tone={STATUS_TONE[d.status] ?? 'neutral'}>{statusLabel(d.status)}</Badge></td>
            <td className="py-2 pr-4 tabular-nums">{d.attempts}</td>
            <td className="py-2 pr-4 text-muted tabular-nums">{when(d.created_at)}</td>
            <td className="py-2 pr-4 text-muted tabular-nums">{d.sent_at ? when(d.sent_at) : '—'}</td>
            <td className="py-2 text-danger">{d.last_error ?? ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function WebhookRow({ w }: { w: Webhook }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const test = useMutation({
    mutationFn: () => api.testWebhook(w.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['webhook-deliveries', w.id] }),
  })
  const remove = useMutation({
    mutationFn: () => api.deleteWebhook(w.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['webhooks'] }),
  })
  return (
    <li className="py-4" data-testid={`webhook-${w.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone="info" dot={false} translate="no">{kindLabel(w.kind)}</Badge>
            <span className="font-semibold text-fg">{w.name || kindLabel(w.kind)}</span>
            {!w.active && <Badge>{t('admin.webhooks.inactive')}</Badge>}
          </div>
          <p className="truncate font-mono text-xs text-muted">{w.url_hint}</p>
          <p className="text-sm text-muted">{w.events.map(eventLabel).join(' · ') || t('admin.webhooks.noEvents')}</p>
          <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
            {t('admin.webhooks.lastDelivery')} {w.last_status
              ? <><Badge tone={STATUS_TONE[w.last_status] ?? 'neutral'}>{statusLabel(w.last_status)}</Badge>{w.last_delivery_at && ` ${when(w.last_delivery_at)}`}</>
              : t('admin.webhooks.noneYet')}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={test.isPending} onClick={() => test.mutate()}>{t('admin.webhooks.sendTest')}</Button>
          <Button size="sm" variant="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? t('admin.webhooks.hideDeliveries') : t('admin.webhooks.deliveries')}</Button>
          <ConfirmButton
            size="sm" variant="danger" disabled={remove.isPending}
            title={t('admin.webhooks.deleteTitle', { name: w.name || kindLabel(w.kind) })} body={t('admin.webhooks.deleteBody')}
            confirmLabel={t('admin.webhooks.deleteConfirm')} onConfirm={() => remove.mutate()}
          >
            {t('admin.webhooks.delete')}
          </ConfirmButton>
        </div>
      </div>
      {test.isSuccess && <p role="status" className="mt-2 text-sm text-success">{t('admin.webhooks.testQueued')}</p>}
      <div className="mt-2"><ErrorNote error={test.error ?? remove.error} /></div>
      {open && <div className="mt-4 overflow-x-auto"><Deliveries id={w.id} /></div>}
    </li>
  )
}

function AddIntegration({ events, onCreated }: { events: string[]; onCreated: (w: NewWebhook) => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [kind, setKind] = useState<WebhookKind>('slack')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [selected, setSelected] = useState<string[]>(['card_created', 'decision_made'].filter((e) => events.includes(e)))
  const create = useMutation({
    mutationFn: () => api.createWebhook({ kind, name: name.trim(), url: url.trim(), events: events.filter((e) => selected.includes(e)) }),
    onSuccess: (w) => {
      onCreated(w)
      setName('')
      setUrl('')
      qc.invalidateQueries({ queryKey: ['webhooks'] })
    },
  })
  const k = KINDS.find((x) => x.value === kind)!
  const valid = !!url.trim() && selected.length > 0
  return (
    <form className="max-w-lg space-y-6" onSubmit={(e) => { e.preventDefault(); if (valid) create.mutate() }}>
      <Field label={t('admin.webhooks.kindLabel')} hint={t(`admin.webhooks.help.${kind}`)}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as WebhookKind)} data-testid="webhook-kind">
          {KINDS.map((x) => <option key={x.value} value={x.value}>{t(`admin.webhooks.kind.${x.value}`)}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.webhooks.name')}>
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="#decisions" maxLength={80} data-testid="webhook-name" />
      </Field>
      <Field label={t('admin.webhooks.url')}>
        <Input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={k.placeholder} maxLength={2000} data-testid="webhook-url" />
      </Field>
      <fieldset>
        <legend className="text-sm font-semibold text-fg">{t('admin.webhooks.notify')}</legend>
        {events.map((e) => (
          <Checkbox key={e} checked={selected.includes(e)} data-testid={`webhook-event-${e}`} label={eventLabel(e)}
            onChange={(ev) => setSelected(ev.target.checked ? [...selected, e] : selected.filter((x) => x !== e))} />
        ))}
      </fieldset>
      <ErrorNote error={create.error} />
      <Button type="submit" variant="primary" disabled={!valid || create.isPending} data-testid="webhook-create">{t('admin.webhooks.add')}</Button>
    </form>
  )
}

export default function Webhooks() {
  const { t } = useTranslation()
  const list = useQuery({ queryKey: ['webhooks'], queryFn: api.webhooks })
  const [created, setCreated] = useState<NewWebhook | null>(null)
  return (
    <div className="space-y-12">
      <Section title={t('admin.webhooks.title')} description={t('admin.webhooks.lead')}>
        {created?.signing_secret && (
          <Notice tone="warning" className="mb-6" role="status" data-testid="webhook-secret-created">
            <p className="font-semibold">{t('admin.webhooks.copySecret')}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-sm bg-panel px-2 py-1 font-mono text-sm" data-testid="webhook-secret-value">{created.signing_secret}</code>
              <CopyButton value={created.signing_secret} />
              <Button size="sm" variant="quiet" onClick={() => setCreated(null)}>{t('admin.done')}</Button>
            </div>
            <p className="mt-2 text-sm">
              {t('admin.webhooks.verifyHeader')} <code>X-Extensyv-Signature: t=&lt;unix&gt;,v1=&lt;hex&gt;</code>{t('admin.webhooks.verifyOver')}{' '}
              <code>"&lt;t&gt;.&lt;raw body&gt;"</code>{t('admin.webhooks.verifyEnd')}
            </p>
          </Notice>
        )}
        <ErrorNote error={list.error} />
        {list.data && (
          list.data.webhooks.length === 0
            ? <p className="text-base text-muted">{t('admin.webhooks.empty')}</p>
            : <ul className="divide-y divide-border border-y border-border" data-testid="webhook-list">{list.data.webhooks.map((w) => <WebhookRow key={w.id} w={w} />)}</ul>
        )}
        {!list.data && !list.error && <Loading />}
      </Section>
      {list.data && (
        <Section layout="settings" title={t('admin.webhooks.addTitle')} description={t('admin.webhooks.addLead')}>
          <AddIntegration events={list.data.events} onCreated={setCreated} />
        </Section>
      )}
    </div>
  )
}
