import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import Card from '../components/Card'
import { Badge, Empty, ErrorNote } from '../components/ui'
import { when } from '../lib/format'

export default function Inbox() {
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const pending = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const answered = useQuery({ queryKey: ['cards', 'answered'], queryFn: () => api.cards('answered'), refetchInterval: poll })
  const [errorFor, setErrorFor] = useState<{ id: string; error: unknown } | null>(null)

  const respond = useMutation({
    mutationFn: (v: { id: string; response: 'approve' | 'object' | 'takeover'; option?: string; note?: string }) =>
      api.respond(v.id, v.response, v.option, v.note),
    onMutate: () => setErrorFor(null),
    onError: (error, v) => setErrorFor({ id: v.id, error }),
    onSettled: () => { qc.invalidateQueries({ queryKey: ['cards'] }); qc.invalidateQueries({ queryKey: ['decision'] }); qc.invalidateQueries({ queryKey: ['decisions'] }); qc.invalidateQueries({ queryKey: ['meenoes'] }); qc.invalidateQueries({ queryKey: ['ledger'] }) },
  })

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Inbox</h1>
        <p className="text-sm text-slate-500">You are only pinged when a decision needs you. Silence means the agents are handling it.</p>
      </div>

      {pending.data && pending.data.length === 0 && <Empty>Nothing needs you right now.</Empty>}
      <div className="space-y-6" data-testid="pending-cards">
        {pending.data?.map((c) => (
          <div key={c.id} className="space-y-2">
            <Card
              card={c} busy={respond.isPending}
              onRespond={(response, option, note) => respond.mutate({ id: c.id, response, option, note })}
            />
            {errorFor?.id === c.id && <ErrorNote error={errorFor.error} />}
            <div className="text-right text-xs"><Link className="text-indigo-600 hover:underline" to={`/meenoes/${c.meenoe_id}/room?d=${c.decision_id}`}>Open the discussion →</Link></div>
          </div>
        ))}
      </div>

      {answered.data && answered.data.length > 0 && (
        <section>
          <h2 className="mb-2 text-sm font-semibold text-slate-700">Answered</h2>
          <ul className="divide-y divide-slate-100 rounded-xl bg-white ring-1 ring-slate-200" data-testid="answered-cards">
            {answered.data.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                <div>
                  <div className="font-medium text-slate-900">{c.decision_title}</div>
                  <div className="text-xs text-slate-500">{c.payload.summary} · {when(c.response_at)}</div>
                </div>
                <Badge tone={c.response === 'approve' ? 'green' : c.response === 'object' ? 'amber' : 'violet'}>{c.response}</Badge>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}