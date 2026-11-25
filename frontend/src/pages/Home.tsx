import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ArrowRight, Plus } from 'lucide-react'
import { api, useMe } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { Avatar, Badge, EmptyState, Loading, PageHeader, Section, buttonClass, cn } from '../components/ui'
import People from '../components/People'
import { decisionState, meenoeTone, when, type Tone } from '../lib/format'
import type { CardView, Meenoe } from '../types'

/** What this Meenoe needs from me next, in one line. */
function nextAction(m: Meenoe, me: string, cards: CardView[]): { text: string; tone: Tone } {
  const waiting = cards.filter((c) => c.meenoe_id === m.id).length
  if (waiting) return { text: waiting === 1 ? 'A card is waiting for you' : `${waiting} cards are waiting for you`, tone: 'accent' }
  const mine = m.participants.find((p) => p.user_id === me)
  const locked = m.participants.filter((p) => p.locked).length
  switch (m.status) {
    case 'setup':
      if (mine && !mine.locked) return { text: mine.configured ? 'Your mandate is not locked' : 'Your mandate is not set', tone: 'warn' }
      return { text: `${locked} of ${m.participants.length} mandates locked`, tone: 'neutral' }
    case 'locked':
      return m.owner_id === me ? { text: 'Ready to start', tone: 'ink' } : { text: `Starts ${when(m.start_time)}`, tone: 'neutral' }
    case 'running':
      return { text: 'The agents are deliberating', tone: 'neutral' }
    case 'closed': {
      const decided = m.decision_summaries.filter((d) => d.status === 'decided').length
      return { text: `Closed · ${decided} of ${m.decision_summaries.length} decided`, tone: 'neutral' }
    }
  }
}

const TONE_TEXT: Record<Tone, string> = {
  neutral: 'text-muted', ink: 'text-ink', accent: 'text-accent', approve: 'text-approve', warn: 'text-warn-ink',
}

export default function Home() {
  const me = useMe().data
  const userId = me?.user.id
  const poll = usePollWhenOffline()
  const { data, isLoading } = useQuery({ queryKey: ['meenoes', userId], queryFn: api.meenoes, refetchInterval: poll })
  const cards = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const canCreate = me?.membership.role !== 'auditor'
  const newButton = canCreate && (
    <Link to="/meenoes/new" className={buttonClass('primary')} data-testid="new-meenoe">
      <Plus aria-hidden className="h-4 w-4" strokeWidth={2} />New Meenoe
    </Link>
  )
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow={me?.org.name}
        title="Meenoes"
        lead="Each one replaces a meeting. Agents argue the mandates; you decide on one page."
        actions={newButton}
      />
      {isLoading && <Loading />}
      {data && data.length === 0 && (
        <EmptyState
          title="No Meenoes yet"
          action={newButton}
        >
          <p>
            Start one for a decision you would otherwise call a meeting for: name the decision, invite the people,
            set the constraints. Everyone then writes a private mandate for their agent.
          </p>
          <p className="mt-2 text-caption">
            For the demo, run <code className="rounded-sm bg-sunken px-1 text-micro">python -m app.cli seed-demo</code> in <code className="rounded-sm bg-sunken px-1 text-micro">backend/</code>.
          </p>
        </EmptyState>
      )}
      {data && data.length > 0 && (
        <ol className="border-b border-rule" aria-label="Meenoes">
          {data.map((m) => {
            const next = nextAction(m, userId ?? '', cards.data ?? [])
            return (
              <li key={m.id} className="border-t border-rule first:border-t-0">
                <Link
                  to={`/meenoes/${m.id}`} data-testid="meenoe-item"
                  className="group grid gap-x-8 gap-y-2 py-6 md:grid-cols-[minmax(0,1fr)_16rem]"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                      <h2 className="font-serif text-title font-medium text-ink decoration-accent decoration-1 underline-offset-[6px] group-hover:underline">{m.title}</h2>
                      <Badge tone={meenoeTone[m.status]}>{m.status}</Badge>
                    </div>
                    {m.objective && <p className="mt-1 line-clamp-2 max-w-[68ch] text-body text-muted">{m.objective}</p>}
                    {m.decision_summaries.length > 0 && (
                      <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-caption">
                        {m.decision_summaries.map((d) => {
                          const s = decisionState(d.status, d.phase)
                          return (
                            <li key={d.id} className="flex items-baseline gap-2">
                              <span className="text-ink">{d.title}</span>
                              <span className={TONE_TEXT[s.tone]}>{s.label}</span>
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </div>
                  <div className="flex flex-col gap-2 md:items-end md:text-right">
                    <span className={cn('inline-flex items-center gap-2 text-body font-medium', TONE_TEXT[next.tone])}>
                      {next.text}
                      {(next.tone === 'accent' || next.tone === 'warn') && <ArrowRight aria-hidden className="h-4 w-4" strokeWidth={1.75} />}
                    </span>
                    <span className="text-caption text-muted tabular-nums">{when(m.start_time)} · {m.duration_minutes} min</span>
                    <span className="flex -space-x-1" role="img" aria-label={`Participants: ${m.participants.map((p) => p.name).join(', ')}`}>
                      {m.participants.map((p) => <Avatar key={p.user_id} name={p.name} size="sm" className="ring-2 ring-paper" />)}
                    </span>
                  </div>
                </Link>
              </li>
            )
          })}
        </ol>
      )}
      <Section
        className="mt-16" title="People"
        description={`Everyone in ${me?.org.name ?? 'your organization'} you can invite. Each person has one advocate agent.`}
      >
        <People />
      </Section>
    </div>
  )
}
