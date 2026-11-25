import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ShieldAlert, ShieldCheck } from 'lucide-react'
import { api } from '../../api/client'
import { Button, EmptyState, ErrorNote, Section, Select, TABLE, TBODY, TD, TH, THEAD, cn } from '../../components/ui'
import { when } from '../../lib/format'

export default function AuditLog() {
  const [type, setType] = useState('')
  const all = useQuery({ queryKey: ['audit', ''], queryFn: () => api.audit(undefined, 500) })
  const filtered = useQuery({ queryKey: ['audit', type], queryFn: () => api.audit(type, 500), enabled: !!type })
  const events = type ? filtered.data : all.data
  const types = useMemo(() => [...new Set((all.data ?? []).map((e) => e.event_type))].sort(), [all.data])
  const verify = useMutation({ mutationFn: api.verifyAudit })
  const [open, setOpen] = useState<string | null>(null)
  return (
    <Section
      title="Audit log"
      description="Sign-ins, membership and settings changes, exports. Hash-chained, so any edit is detectable."
      action={
        <div className="flex flex-wrap items-center gap-2">
          <Select aria-label="Event type" data-testid="audit-filter" className="!w-56" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All events</option>
            {types.map((t) => <option key={t} value={t}>{t}</option>)}
          </Select>
          <Button onClick={() => verify.mutate()} disabled={verify.isPending} data-testid="audit-verify">
            <ShieldCheck aria-hidden className="h-4 w-4" strokeWidth={1.75} />Verify chain
          </Button>
        </div>
      }
    >
      <div aria-live="polite">
        {verify.data && (
          <div role="status" data-testid="audit-verify-result"
            className={cn('mb-6 flex items-center gap-4 border-y-2 py-4', verify.data.ok ? 'border-approve' : 'border-accent')}>
            {verify.data.ok
              ? <ShieldCheck aria-hidden className="h-6 w-6 shrink-0 text-approve" strokeWidth={1.75} />
              : <ShieldAlert aria-hidden className="h-6 w-6 shrink-0 text-accent" strokeWidth={1.75} />}
            <p className="font-serif text-lead text-ink">
              {verify.data.ok
                ? <>Chain verified · <span className="tabular-nums">{verify.data.events}</span> entries, none altered</>
                : <>Chain broken at entry {verify.data.broken_at}</>}
            </p>
          </div>
        )}
      </div>
      <ErrorNote error={all.error ?? filtered.error ?? verify.error} />
      {events && events.length === 0 && <EmptyState title="No events" />}
      {events && events.length > 0 && (
        <div className="overflow-x-auto">
          <table className={TABLE} data-testid="audit-table">
            <thead className={THEAD}>
              <tr><th className={TH}>#</th><th className={TH}>When</th><th className={TH}>Event</th><th className={TH}>Actor</th><th className={TH}>Target</th><th className={TH}>IP</th></tr>
            </thead>
            <tbody className={TBODY}>
              {events.map((e) => (
                <tr key={e.id} className="cursor-pointer align-top hover:bg-sunken" onClick={() => setOpen(open === e.id ? null : e.id)}>
                  <td className={`${TD} text-caption text-muted tabular-nums`}>{e.seq}</td>
                  <td className={`${TD} text-caption whitespace-nowrap text-muted tabular-nums`}>{when(e.created_at)}</td>
                  <td className={TD}>
                    <button
                      type="button" aria-expanded={open === e.id} className="min-h-11 text-left font-mono text-caption text-ink hover:underline"
                      onClick={(ev) => { ev.stopPropagation(); setOpen(open === e.id ? null : e.id) }}
                    >
                      {e.event_type}
                    </button>
                    {open === e.id && (
                      <pre className="mt-2 max-h-60 overflow-auto rounded-md bg-sunken p-4 text-micro text-ink">
                        {JSON.stringify(e.payload, null, 2)}{'\n'}hash {e.hash}
                      </pre>
                    )}
                  </td>
                  <td className={TD}>{e.actor_name}</td>
                  <td className={TD}>{e.target_name ?? e.target_id ?? '—'}</td>
                  <td className={`${TD} font-mono text-micro text-muted`}>{e.ip ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  )
}