import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Button, Empty, ErrorNote, Panel, Select } from '../../components/ui'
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
    <Panel
      title="Audit log"
      action={
        <div className="flex items-center gap-2">
          <Select aria-label="Event type" data-testid="audit-filter" className="!w-56 !py-1" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All events</option>
            {types.map((t) => <option key={t} value={t}>{t}</option>)}
          </Select>
          <Button size="sm" onClick={() => verify.mutate()} disabled={verify.isPending} data-testid="audit-verify">Verify</Button>
        </div>
      }
    >
      <p className="mb-3 text-sm text-slate-500">Sign-ins, membership and settings changes, exports. Hash-chained, so any edit is detectable.</p>
      {verify.data && (
        <div role="status" data-testid="audit-verify-result" className={`mb-3 rounded-lg px-3 py-2 text-sm ring-1 ${verify.data.ok ? 'bg-emerald-50 text-emerald-800 ring-emerald-200' : 'bg-red-50 text-red-800 ring-red-200'}`}>
          {verify.data.ok ? `Chain intact: ${verify.data.events} events, none altered.` : `Chain broken at event ${verify.data.broken_at}.`}
        </div>
      )}
      <ErrorNote error={all.error ?? filtered.error ?? verify.error} />
      {events && events.length === 0 && <Empty>No events.</Empty>}
      {events && events.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="audit-table">
            <thead className="text-left text-xs text-slate-500">
              <tr><th className="pb-2 font-medium">#</th><th className="pb-2 font-medium">When</th><th className="pb-2 font-medium">Event</th><th className="pb-2 font-medium">Actor</th><th className="pb-2 font-medium">Target</th><th className="pb-2 font-medium">IP</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {events.map((e) => (
                <tr key={e.id} className="cursor-pointer align-top hover:bg-slate-50" onClick={() => setOpen(open === e.id ? null : e.id)}>
                  <td className="py-2 pr-3 text-xs text-slate-400">{e.seq}</td>
                  <td className="py-2 pr-3 text-xs whitespace-nowrap text-slate-500">{when(e.created_at)}</td>
                  <td className="py-2 pr-3">
                    <code className="text-xs">{e.event_type}</code>
                    {open === e.id && (
                      <pre className="mt-2 max-h-60 overflow-auto rounded-lg bg-slate-900 p-2 text-xs text-slate-100">
                        {JSON.stringify(e.payload, null, 2)}{'\n'}hash {e.hash}
                      </pre>
                    )}
                  </td>
                  <td className="py-2 pr-3">{e.actor_name}</td>
                  <td className="py-2 pr-3">{e.target_name ?? e.target_id ?? '—'}</td>
                  <td className="py-2 text-xs text-slate-500">{e.ip ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
