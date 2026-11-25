import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { api } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import Card from '../components/Card'
import { Badge, EmptyState, ErrorNote, PageHeader, Section, useToast } from '../components/ui'
import { when } from '../lib/format'

const DONE = {
  approve: 'Approved. The decision is recorded in the ledger.',
  object: 'Objection sent. The agents deliberate again and come back with a revised card.',
  takeover: 'You have the floor. The agents are paused.',
} as const

export default function Inbox() {
  const qc = useQueryClient()
  const toast = useToast()
  const poll = usePollWhenOffline()
  const pending = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const answered = useQuery({ queryKey: ['cards', 'answered'], queryFn: () => api.cards('answered'), refetchInterval: poll })
  const [errorFor, setErrorFor] = useState<{ id: string; error: unknown } | null>(null)
  const respond = useMutation({
    mutationFn: (v: { id: string; response: 'approve' | 'object' | 'takeover'; option?: string; note?: string }) =>
      api.respond(v.id, v.response, v.option, v.note),
    onMutate: () => setErrorFor(null),
    onSuccess: (_, v) => toast(DONE[v.response], v.response === 'approve' ? 'approve' : 'neutral'),
    onError: (error, v) => setErrorFor({ id: v.id, error }),
    onSettled: () => { qc.invalidateQueries({ queryKey: ['cards'] }); qc.invalidateQueries({ queryKey: ['decision'] }); qc.invalidateQueries({ queryKey: ['decisions'] }); qc.invalidateQueries({ queryKey: ['meenoes'] }); qc.invalidateQueries({ queryKey: ['ledger'] }) },
  })
  const n = pending.data?.length ?? 0
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Inbox"
        lead="You are only asked when a decision needs you. Silence means the agents are handling it."
      >
        <p className="mt-4 text-body font-medium text-accent" aria-live="polite">
          {n === 0 ? '' : n === 1 ? 'One card is waiting for you.' : `${n} cards are waiting for you.`}
        </p>
      </PageHeader>
      {pending.data && n === 0 && (
        <EmptyState title="Nothing to decide">
          When the agents converge, or cannot, the card for your decision appears here.
        </EmptyState>
      )}
      <div className="space-y-12" data-testid="pending-cards">
        {pending.data?.map((c) => (
          <div key={c.id} className="space-y-2">
            <Card
              card={c} busy={respond.isPending}
              onRespond={(response, option, note) => respond.mutate({ id: c.id, response, option, note })}
            />
            {errorFor?.id === c.id && <ErrorNote error={errorFor.error} />}
            <div className="flex justify-end">
              <Link
                className="inline-flex min-h-11 items-center gap-2 text-caption font-medium text-accent hover:underline"
                to={`/meenoes/${c.meenoe_id}/room?d=${c.decision_id}`}
              >
                Read the deliberation<ArrowRight aria-hidden className="h-4 w-4" strokeWidth={1.75} />
              </Link>
            </div>
          </div>
        ))}
      </div>
      {answered.data && answered.data.length > 0 && (
        <Section className="mt-16" title="Answered" description="The cards you have responded to, newest first.">
          <ul className="divide-y divide-rule border-b border-rule" data-testid="answered-cards">
            {answered.data.map((c) => (
              <li key={c.id} className="grid gap-x-8 gap-y-1 py-4 sm:grid-cols-[minmax(0,1fr)_auto]">
                <div className="min-w-0">
                  <div className="font-semibold text-ink">{c.decision_title}</div>
                  <div className="text-caption text-muted">{c.payload.summary}</div>
                </div>
                <div className="flex items-center gap-4 sm:justify-end">
                  <Badge tone={c.response === 'approve' ? 'approve' : c.response === 'object' ? 'accent' : 'ink'}>{c.response}</Badge>
                  <span className="text-caption text-muted tabular-nums">{when(c.response_at)}</span>
                </div>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  )
}
