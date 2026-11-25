import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ConfirmButton, ErrorNote, Field, Input, Loading, Notice, Section, Select, TABLE, TBODY, TH, THEAD } from '../../components/ui'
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

const STATUS_TONE: Record<string, Tone> = { sent: 'approve', failed: 'accent', queued: 'warn', sending: 'ink' }

function Deliveries({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['webhook-deliveries', id], queryFn: () => api.webhookDeliveries(id) })
  if (q.error) return <ErrorNote error={q.error} />
  if (!q.data) return <Loading />
  if (q.data.length === 0) return <p className="text-caption text-muted">No deliveries yet.</p>
  return (
    <table className={`${TABLE} text-caption`} data-testid={`webhook-deliveries-${id}`}>
      <thead className={THEAD}>
        <tr><th className={TH}>Event</th><th className={TH}>Status</th><th className={TH}>Attempts</th><th className={TH}>Queued</th><th className={TH}>Sent</th><th className={TH}>Last error</th></tr>
      </thead>
      <tbody className={TBODY}>
        {q.data.map((d: WebhookDelivery) => (
          <tr key={d.id}>
            <td className="py-2 pr-4">{d.event === 'test' ? 'Test' : eventLabel(d.event)}</td>
            <td className="py-2 pr-4"><Badge tone={STATUS_TONE[d.status] ?? 'neutral'}>{d.status}</Badge></td>
            <td className="py-2 pr-4 tabular-nums">{d.attempts}</td>
            <td className="py-2 pr-4 text-muted tabular-nums">{when(d.created_at)}</td>
            <td className="py-2 pr-4 text-muted tabular-nums">{d.sent_at ? when(d.sent_at) : '—'}</td>
            <td className="py-2 text-accent">{d.last_error ?? ''}</td>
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
    <li className="py-4" data-testid={`webhook-${w.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone="ink" dot={false}>{KIND_LABEL[w.kind]}</Badge>
            <span className="font-semibold text-ink">{w.name || KIND_LABEL[w.kind]}</span>
            {!w.active && <Badge>inactive</Badge>}
          </div>
          <p className="truncate font-mono text-micro text-muted">{w.url_hint}</p>
          <p className="text-caption text-muted">{w.events.map(eventLabel).join(' · ') || 'No events'}</p>
          <p className="flex flex-wrap items-center gap-2 text-caption text-muted">
            Last delivery: {w.last_status
              ? <><Badge tone={STATUS_TONE[w.last_status] ?? 'neutral'}>{w.last_status}</Badge>{w.last_delivery_at && ` ${when(w.last_delivery_at)}`}</>
              : 'none yet'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={test.isPending} onClick={() => test.mutate()}>Send test</Button>
          <Button size="sm" variant="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide deliveries' : 'Deliveries'}</Button>
          <ConfirmButton
            size="sm" variant="danger" disabled={remove.isPending}
            title={`Delete “${w.name || KIND_LABEL[w.kind]}”?`} body="Notifications to it stop immediately."
            confirmLabel="Delete integration" onConfirm={() => remove.mutate()}
          >
            Delete
          </ConfirmButton>
        </div>
      </div>
      {test.isSuccess && <p role="status" className="mt-2 text-caption text-approve">Test queued; it is delivered within a few seconds.</p>}
      <div className="mt-2"><ErrorNote error={test.error ?? remove.error} /></div>
      {open && <div className="mt-4 overflow-x-auto"><Deliveries id={w.id} /></div>}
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
    <form className="max-w-lg space-y-6" onSubmit={(e) => { e.preventDefault(); if (valid) create.mutate() }}>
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
      <fieldset>
        <legend className="text-caption font-semibold text-ink">Notify when</legend>
        {events.map((e) => (
          <Checkbox key={e} checked={selected.includes(e)} data-testid={`webhook-event-${e}`} label={eventLabel(e)}
            onChange={(ev) => setSelected(ev.target.checked ? [...selected, e] : selected.filter((x) => x !== e))} />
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
    <div className="space-y-12">
      <Section title="Integrations" description="Messages contain titles and a link only; deliberation content stays in Meenoe.">
        {created?.signing_secret && (
          <Notice tone="warn" className="mb-6" role="status" data-testid="webhook-secret-created">
            <p className="font-semibold">Copy this signing secret now. It will not be shown again.</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-sm bg-surface px-2 py-1 font-mono text-caption" data-testid="webhook-secret-value">{created.signing_secret}</code>
              <CopyButton value={created.signing_secret} />
              <Button size="sm" variant="quiet" onClick={() => setCreated(null)}>Done</Button>
            </div>
            <p className="mt-2 text-caption">
              Receivers verify the header <code>X-Meenoe-Signature: t=&lt;unix&gt;,v1=&lt;hex&gt;</code>, where the hex value is
              HMAC-SHA256 with this secret over <code>"&lt;t&gt;.&lt;raw body&gt;"</code>.
            </p>
          </Notice>
        )}
        <ErrorNote error={list.error} />
        {list.data && (
          list.data.webhooks.length === 0
            ? <p className="text-body text-muted">No integrations yet.</p>
            : <ul className="divide-y divide-rule border-y border-rule" data-testid="webhook-list">{list.data.webhooks.map((w) => <WebhookRow key={w.id} w={w} />)}</ul>
        )}
        {!list.data && !list.error && <Loading />}
      </Section>
      {list.data && (
        <Section title="Add integration" description="Slack, Microsoft Teams, or any endpoint that accepts a signed JSON POST.">
          <AddIntegration events={list.data.events} onCreated={setCreated} />
        </Section>
      )}
    </div>
  )
}
