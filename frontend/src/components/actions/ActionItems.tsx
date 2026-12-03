import { useEffect, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Check, ExternalLink, ListTodo, Pencil, X } from 'lucide-react'
import { api } from '../../api/client'
import { day, fullDate, type Tone } from '../../lib/format'
import type { ActionItem, ActionItemInput, ActionItemPatch } from '../../types'
import {
  Avatar, Badge, Button, DataTable, Dialog, EmptyState, ErrorNote, Field, IconButton, Input, Select, Textarea, Tooltip, cn, useToast,
  type Column,
} from '../ui'

export const ACTION_STATUSES: ActionItem['status'][] = ['open', 'in_progress', 'done', 'cancelled']
export const STATUS_TONE: Record<ActionItem['status'], Tone> = { open: 'neutral', in_progress: 'info', done: 'success', cancelled: 'neutral' }
export const isOverdue = (a: ActionItem, now = Date.now()) =>
  !!a.due_date && new Date(a.due_date).getTime() < now && a.status !== 'done' && a.status !== 'cancelled'

const toDateInput = (iso?: string | null) => (iso ? iso.slice(0, 10) : '')
/** A due date is a day: stored as the end of the working day, local time. */
const fromDateInput = (v: string) => (v ? new Date(`${v}T17:00:00`).toISOString() : null)

function invalidate(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ['action-items'] })
  qc.invalidateQueries({ queryKey: ['outcome'] })
}

/** Create or edit an action item. Owners pick among the Extensyv's participants and decisions. */
export function ActionItemDialog({ open, onClose, extensyvId, item, extensyvChoices }: {
  open: boolean; onClose: () => void; extensyvId?: string; item?: ActionItem
  /** on the global page: the Extensyvs the new item can belong to */
  extensyvChoices?: { id: string; title: string }[]
}) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [mid, setMid] = useState(extensyvId ?? item?.extensyv_id ?? extensyvChoices?.[0]?.id ?? '')
  const [title, setTitle] = useState(item?.title ?? '')
  const [detail, setDetail] = useState(item?.detail ?? '')
  const [owner, setOwner] = useState(item?.owner_id ?? '')
  const [due, setDue] = useState(toDateInput(item?.due_date))
  const [decision, setDecision] = useState(item?.decision_id ?? '')
  useEffect(() => { if (!mid && extensyvChoices?.length) setMid(extensyvChoices[0].id) }, [mid, extensyvChoices])
  const extensyv = useQuery({ queryKey: ['extensyv', mid], queryFn: () => api.extensyv(mid), enabled: open && !!mid })
  const save = useMutation({
    mutationFn: () => {
      if (item) {
        const patch: ActionItemPatch = { title: title.trim(), detail: detail.trim(), owner_id: owner || null, due_date: fromDateInput(due) }
        return api.updateActionItem(item.id, patch)
      }
      const body: ActionItemInput = { title: title.trim(), detail: detail.trim(), owner_id: owner || null, due_date: fromDateInput(due), decision_id: decision || null }
      return api.createActionItem(mid, body)
    },
    onSuccess: () => { invalidate(qc); toast(item ? t('actions.saved') : t('actions.created'), 'success'); onClose() },
  })
  const people = extensyv.data?.participants ?? []
  return (
    <Dialog
      open={open} onClose={onClose} title={item ? t('actions.edit') : t('actions.new')}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" onClick={() => save.mutate()} loading={save.isPending} disabled={!title.trim() || !mid} data-testid="action-save">
          {item ? t('common.save') : t('actions.create')}
        </Button>
      </>}
    >
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (title.trim() && mid) save.mutate() }}>
        {!item && !extensyvId && (
          <Field label={t('actions.extensyv')}>
            <Select value={mid} onChange={(e) => setMid(e.target.value)} data-testid="action-extensyv">
              {(extensyvChoices ?? []).map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}
            </Select>
          </Field>
        )}
        <Field label={t('actions.title')}><Input value={title} onChange={(e) => setTitle(e.target.value)} data-testid="action-title" autoFocus maxLength={300} /></Field>
        <Field label={t('actions.detail')} optional><Textarea rows={2} value={detail} onChange={(e) => setDetail(e.target.value)} maxLength={4000} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('actions.owner')}>
            <Select value={owner} onChange={(e) => setOwner(e.target.value)} data-testid="action-owner">
              <option value="">{t('actions.unassigned')}</option>
              {people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
            </Select>
          </Field>
          <Field label={t('actions.due')} optional><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} data-testid="action-due" /></Field>
        </div>
        {!item && (extensyv.data?.decision_summaries.length ?? 0) > 0 && (
          <Field label={t('actions.decision')} optional>
            <Select value={decision} onChange={(e) => setDecision(e.target.value)}>
              <option value="">{t('actions.noDecision')}</option>
              {extensyv.data!.decision_summaries.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
            </Select>
          </Field>
        )}
        <ErrorNote error={save.error} />
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

const SYSTEM_LABEL: Record<string, string> = { jira: 'Jira', linear: 'Linear', asana: 'Asana' }

/** Where an item is mirrored in the team's tracker, with the sync state. */
export function TrackerLink({ a }: { a: ActionItem }) {
  const { t } = useTranslation()
  if (!a.external_system) return null
  const label = SYSTEM_LABEL[a.external_system] ?? a.external_system
  const tone: Tone = a.sync_status === 'failed' ? 'danger' : a.sync_status === 'synced' ? 'success' : 'neutral'
  const chip = (
    <Badge tone={tone} icon={ExternalLink} data-testid="tracker-link">
      <span translate="no">{label}</span>{a.sync_status ? ` · ${t(`actions.sync.${a.sync_status}`, { defaultValue: a.sync_status })}` : ''}
    </Badge>
  )
  return a.external_url
    ? <a href={a.external_url} target="_blank" rel="noopener noreferrer" className="inline-flex rounded-sm hover:opacity-80" aria-label={t('actions.openIn', { system: label })}>{chip}</a>
    : chip
}

/** Action items as a table: owner, due (overdue in bold with a label), status; accept or dismiss agent proposals;
 * edit, reassign and change status where allowed (owner of the Extensyv: everything; assignee: the status). */
export function ActionItemsTable({ rows, loading, error, onRetry, me, ownerOf, showExtensyv, empty, caption }: {
  rows: ActionItem[] | undefined; loading?: boolean; error?: unknown; onRetry?: () => void; me: string
  /** who owns the Extensyv an item belongs to (they may change anything) */
  ownerOf: (extensyvId: string) => string | undefined
  showExtensyv?: boolean; empty?: ReactNode; caption?: string
}) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [editing, setEditing] = useState<ActionItem | null>(null)
  const patch = useMutation({
    mutationFn: ({ id, b }: { id: string; b: ActionItemPatch }) => api.updateActionItem(id, b),
    onError: (e) => toast((e as Error).message, 'danger'),
    onSettled: () => invalidate(qc),
  })
  const cols: Column<ActionItem>[] = [
    {
      id: 'title', header: t('actions.col.action'), sort: (a) => a.title,
      cell: (a) => (
        <div className="min-w-0">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-medium text-fg">{a.title}</span>
            {a.proposed && <Badge dot={false} data-testid="proposed">{t('actions.proposed')}</Badge>}
            <TrackerLink a={a} />
          </span>
          {a.detail && <span className="mt-0.5 line-clamp-1 block text-sm text-muted">{a.detail}</span>}
          {showExtensyv && a.extensyv_title && <Link to={`/extensyvs/${a.extensyv_id}/actions`} className="block truncate text-sm text-muted hover:text-fg">{a.extensyv_title}</Link>}
        </div>
      ),
    },
    {
      id: 'owner', header: t('actions.col.owner'), width: '10rem', hideBelow: 'sm', sort: (a) => a.owner_name ?? '~',
      cell: (a) => a.owner_id
        ? <span className="flex min-w-0 items-center gap-2 text-sm text-fg"><Avatar name={a.owner_name ?? a.owner_id} size="xs" /><span className="truncate">{a.owner_name ?? a.owner_id}</span></span>
        : <span className="text-sm text-faint">{t('actions.unassigned')}</span>,
    },
    {
      id: 'due', header: t('actions.col.due'), width: '8.5rem', align: 'right', sort: (a) => a.due_date ?? '9999',
      cell: (a) => {
        if (!a.due_date) return <span className="text-sm text-faint">—</span>
        const late = isOverdue(a)
        return (
          <Tooltip content={fullDate(a.due_date)}>
            <span className={cn('inline-flex items-center gap-1.5 text-sm', late ? 'font-medium text-fg' : 'text-muted')} data-testid={late ? 'overdue' : undefined}>
              {late && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-danger" />}
              {late && <span>{t('actions.overdue')} ·</span>}{day(a.due_date)}
            </span>
          </Tooltip>
        )
      },
    },
    {
      id: 'status', header: t('actions.col.status'), width: '9.5rem', sort: (a) => a.status,
      cell: (a) => {
        const canStatus = ownerOf(a.extensyv_id) === me || a.owner_id === me
        if (!canStatus || a.proposed) return <Badge tone={STATUS_TONE[a.status]}>{t(`actions.status.${a.status}`)}</Badge>
        return (
          <Select
            aria-label={t('actions.statusOf', { title: a.title })} value={a.status} className="w-[8.5rem]" data-testid="action-status"
            onChange={(e) => patch.mutate({ id: a.id, b: { status: e.target.value as ActionItem['status'] } })}
          >
            {ACTION_STATUSES.map((s) => <option key={s} value={s}>{t(`actions.status.${s}`)}</option>)}
          </Select>
        )
      },
    },
    {
      id: 'act', header: <span className="sr-only">{t('common.actions')}</span>, width: '11rem', align: 'right',
      cell: (a) => {
        const owner = ownerOf(a.extensyv_id) === me
        if (!owner) return null
        return (
          <span className="flex justify-end gap-1">
            {a.proposed && a.status !== 'cancelled' && (
              <>
                <Button size="sm" variant="secondary" data-testid="action-accept" onClick={() => patch.mutate({ id: a.id, b: { proposed: false } })}>
                  <Check aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('actions.accept')}
                </Button>
                <IconButton size="sm" aria-label={t('actions.dismissNamed', { title: a.title })} data-testid="action-dismiss"
                  onClick={() => patch.mutate({ id: a.id, b: { status: 'cancelled' } })}>
                  <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                </IconButton>
              </>
            )}
            <IconButton size="sm" aria-label={t('actions.editNamed', { title: a.title })} onClick={() => setEditing(a)} data-testid="action-edit">
              <Pencil aria-hidden className="h-4 w-4" strokeWidth={1.5} />
            </IconButton>
          </span>
        )
      },
    },
  ]
  return (
    <>
      <DataTable
        caption={caption ?? t('actions.caption')} columns={cols} rows={rows} rowKey={(a) => a.id} loading={loading} error={error} onRetry={onRetry}
        initialSort={{ id: 'due', dir: 'asc' }} rowTestId="action-row"
        rowClassName={(a) => (isOverdue(a) ? 'bg-danger-subtle/40' : a.status === 'cancelled' ? 'opacity-60' : undefined)}
        empty={empty ?? <EmptyState compact icon={ListTodo} title={t('actions.emptyTitle')}>{t('actions.emptyBody')}</EmptyState>}
      />
      {editing && <ActionItemDialog open onClose={() => setEditing(null)} item={editing} />}
    </>
  )
}
