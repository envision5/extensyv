import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel, Select } from '../../components/ui'
import { when, type Tone } from '../../lib/format'
import type { NewWebhook, Webhook, WebhookDelivery, WebhookKind } from '../../types'
import { CopyButton } from './Sso'

const KINDS: { value: WebhookKind; label: string; help: string; placeholder: string }[] = [
  { value: 'slack', label: 'Slack', help: 'Incoming Webhook URL from a Slack app', placeholder: 'https://hooks.slack.com/services/…' },
  { value: 'teams', label: 'Microsoft Teams', help: "In Teams, add the Workflows template 'Post to a channel when a webhook request is received' and paste its URL", placeholder: 'https://….logic.azure.com/…' },
  { value: 'generic', label: 'Generic webhook', help: 'Signed JSON POST to your endpoint', placeholder: 'https://example.com/meenoe-hook' },
]
const KIND_LABEL: Record<WebhookKind, string> = { slack: 'Slack', teams: 'Teams', generic: 'Generic' }

const EVENT_LABELS: Record<string, string> = {
  card_created: 'A decision card is waiting',
  decision_made: 'A decision was made',
  decision_failed: 'A decision failed or expired',
  meenoe_started: 'Deliberation started',
}
const eventLabel = (e: string) => EVENT_LABELS[e] ?? e

const STATUS_TONE: Record<string, Tone> = { sent: 'green', failed: 'red', queued: 'amber', sending: 'sky' }

function Deliveries({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['webhook-deliveries', id], queryFn: () => api.webhookDeliveries(id) })
  if (q.error) return <ErrorNote error={q.error} />
  if (!q.data) return <p className="text-xs text-slate-500">Loading…</p>
  if (q.data.length === 0) return <p className="text-xs text-slate-400">No deliveries yet.</p>
  return (
    <table className="w-full text-xs" data-testid={`webhook-deliveries-${id}`}>
      <thead className="text-left text-slate-500">
        <tr><th className="pb-1 font-medium">Event</th><th className="pb-1 font-medium">Status</th><th className="pb-1 font-medium">Attempts</th><th className="pb-1 font-medium">Queued</th><th className="pb-1 font-medium">Sent</th><th className="pb-1 font-medium">Last error</th></tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {q.data.map((d: WebhookDelivery) => (
          <tr key={d.id}>
            <td className="py-1 pr-2">{d.event === 'test' ? 'Test' : eventLabel(d.event)}</td>
            <td className="py-1 pr-2"><Badge tone={STATUS_TONE[d.status] ?? 'slate'}>{d.status}</Badge></td>
            <td className="py-1 pr-2">{d.attempts}</td>
            <td className="py-1 pr-2 text-slate-500">{when(d.created_at)}</td>
            <td className="py-1 pr-2 text-slate-500">{d.sent_at ? when(d.sent_at) : '—'}</td>
            <td className="py-1 text-red-700">{d.last_error ?? ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function WebhookRow({ w }: { w: Webhook }) {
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
    <li className="py-3" data-testid={`webhook-${w.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-2">
            <Badge tone="indigo">{KIND_LABEL[w.kind]}</Badge>
            <span className="font-medium text-slate-800">{w.name || KIND_LABEL[w.kind]}</span>
            {!w.active && <Badge>inactive</Badge>}
          </div>
          <p className="truncate text-xs text-slate-500"><code>{w.url_hint}</code></p>
          <p className="text-xs text-slate-500">{w.events.map(eventLabel).join(' · ') || 'No events'}</p>
          <p className="text-xs text-slate-500">
            Last delivery: {w.last_status
              ? <><Badge tone={STATUS_TONE[w.last_status] ?? 'slate'}>{w.last_status}</Badge>{w.last_delivery_at && ` ${when(w.last_delivery_at)}`}</>
              : 'none yet'}
          </p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" disabled={test.isPending} onClick={() => test.mutate()}>Send test</Button>
          <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide deliveries' : 'Deliveries'}</Button>
          <Button size="sm" variant="danger" disabled={remove.isPending}
            onClick={() => { if (window.confirm(`Delete "${w.name || KIND_LABEL[w.kind]}"? Notifications to it stop immediately.`)) remove.mutate() }}>
            Delete
          </Button>
        </div>
      </div>
      {test.isSuccess && <p role="status" className="mt-2 text-xs text-emerald-700">Test queued; it is delivered within a few seconds.</p>}
      <div className="mt-2"><ErrorNote error={test.error ?? remove.error} /></div>
      {open && <div className="mt-2 rounded-lg bg-slate-50 p-3"><Deliveries id={w.id} /></div>}
    </li>
  )
}

function AddIntegration({ events, onCreated }: { events: string[]; onCreated: (w: NewWebhook) => void }) {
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
    <form className="max-w-lg space-y-4" onSubmit={(e) => { e.preventDefault(); if (valid) create.mutate() }}>
      <Field label="Kind" hint={k.help}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as WebhookKind)} data-testid="webhook-kind">
          {KINDS.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
        </Select>
      </Field>
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="#decisions" maxLength={80} data-testid="webhook-name" />
      </Field>
      <Field label="URL">
        <Input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={k.placeholder} maxLength={2000} data-testid="webhook-url" />
      </Field>
      <fieldset className="space-y-1">
        <legend className="mb-1 text-xs font-medium text-slate-600">Notify when</legend>
        {events.map((e) => (
          <label key={e} className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={selected.includes(e)} data-testid={`webhook-event-${e}`}
              onChange={(ev) => setSelected(ev.target.checked ? [...selected, e] : selected.filter((x) => x !== e))} />
            {eventLabel(e)}
          </label>
        ))}
      </fieldset>
      <ErrorNote error={create.error} />
      <Button type="submit" variant="primary" disabled={!valid || create.isPending} data-testid="webhook-create">Add integration</Button>
    </form>
  )
}

export default function Integrations() {
  const list = useQuery({ queryKey: ['webhooks'], queryFn: api.webhooks })
  const [created, setCreated] = useState<NewWebhook | null>(null)
  return (
    <div className="space-y-4">
      <Panel title="Integrations">
        <p className="mb-3 text-sm text-slate-500">Messages contain titles and a link only; deliberation content stays in Meenoe.</p>
        {created?.signing_secret && (
          <div className="mb-4 space-y-2 rounded-lg bg-amber-50 p-3 ring-1 ring-amber-200" role="status" data-testid="webhook-secret-created">
            <p className="text-sm font-medium text-amber-900">Copy this signing secret now. It will not be shown again.</p>
            <div className="flex items-center gap-2">
              <code className="flex-1 truncate rounded bg-white px-2 py-1 text-sm ring-1 ring-amber-200" data-testid="webhook-secret-value">{created.signing_secret}</code>
              <CopyButton value={created.signing_secret} />
              <Button size="sm" variant="ghost" onClick={() => setCreated(null)}>Done</Button>
            </div>
            <p className="text-xs text-amber-900">
              Receivers verify the header <code>X-Meenoe-Signature: t=&lt;unix&gt;,v1=&lt;hex&gt;</code>, where the hex value is
              HMAC-SHA256 with this secret over <code>"&lt;t&gt;.&lt;raw body&gt;"</code>.
            </p>
          </div>
        )}
        <ErrorNote error={list.error} />
        {list.data && (
          list.data.webhooks.length === 0
            ? <p className="text-sm text-slate-400">No integrations yet.</p>
            : <ul className="divide-y divide-slate-100" data-testid="webhook-list">{list.data.webhooks.map((w) => <WebhookRow key={w.id} w={w} />)}</ul>
        )}
        {!list.data && !list.error && <p className="text-sm text-slate-500">Loading…</p>}
      </Panel>
      {list.data && (
        <Panel title="Add integration">
          <AddIntegration events={list.data.events} onCreated={setCreated} />
        </Panel>
      )}
    </div>
  )
}
