import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { ArrowRight, Check, Lock, Scale } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { Avatar, BackLink, Badge, Button, ErrorNote, Loading, Notice, PageHeader, Section, Select, buttonClass, cn } from '../components/ui'
import { decisionState, meenoeTone, when } from '../lib/format'
import type { Authority } from '../types'

const STAGES = [
  { key: 'setup', label: 'Set mandates' },
  { key: 'locked', label: 'Locked' },
  { key: 'running', label: 'Deliberating' },
  { key: 'closed', label: 'Closed' },
] as const

export default function MeenoePage() {
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const { data: m, error } = useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id), refetchInterval: poll })
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [inviteId, setInviteId] = useState('')
  const [level, setLevel] = useState<Authority>('consulted')
  const refresh = () => { qc.invalidateQueries({ queryKey: ['meenoe', id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) }
  const lockAll = useMutation({ mutationFn: () => api.lockAll(id), onSuccess: refresh })
  const start = useMutation({ mutationFn: () => api.start(id), onSuccess: refresh })
  const invite = useMutation({ mutationFn: () => api.invite(id, inviteId, level), onSuccess: () => { setInviteId(''); refresh() } })
  if (error) return <ErrorNote error={error} />
  if (!m) return <Loading />
  const isOwner = m.owner_id === me
  const mine = m.participants.find((p) => p.user_id === me)
  const locked = m.participants.filter((p) => p.locked).length
  const invitable = users.data?.filter((u) => !m.participants.some((p) => p.user_id === u.id)) ?? []
  const live = m.status === 'running' || m.status === 'closed'
  const at = STAGES.findIndex((s) => s.key === m.status)
  const owner = m.participants.find((p) => p.user_id === m.owner_id)?.name
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        back={<BackLink to="/">All Meenoes</BackLink>}
        eyebrow={<Badge tone={meenoeTone[m.status]} data-testid="meenoe-status">{m.status}</Badge>}
        title={m.title} titleTestId="meenoe-title"
        lead={m.objective}
        actions={
          <>
            {live && (
              <Link to={`/meenoes/${id}/room`} className={buttonClass('primary')} data-testid="open-room">
                Open the Room<ArrowRight aria-hidden className="h-4 w-4" strokeWidth={1.75} />
              </Link>
            )}
            <Link to={`/meenoes/${id}/ledger`} className={buttonClass('secondary')}>Ledger</Link>
          </>
        }
      >
        <p className="mt-2 text-caption text-muted tabular-nums">
          Starts {when(m.start_time)} · {m.duration_minutes} min · owner {owner}
        </p>
      </PageHeader>

      <ol className="mb-8 grid grid-cols-2 gap-x-4 gap-y-4 sm:grid-cols-4" aria-label="Lifecycle">
        {STAGES.map((s, i) => (
          <li key={s.key} aria-current={i === at ? 'step' : undefined}>
            <div className={cn('h-[3px]', i < at ? 'bg-ink' : i === at ? 'bg-accent' : 'bg-rule')} />
            <div className="flex items-center gap-2 pt-2 text-caption">
              <span className={cn('font-mono text-micro', i <= at ? 'text-ink' : 'text-muted')}>{i + 1}</span>
              <span className={cn(i === at ? 'font-semibold text-ink' : i < at ? 'text-ink' : 'text-muted')}>{s.label}</span>
              {i < at && <Check aria-hidden className="h-4 w-4 text-ink" strokeWidth={2} />}
            </div>
          </li>
        ))}
      </ol>

      <div className="space-y-4">
        {m.status === 'setup' && mine && (
          <Notice
            tone={mine.locked ? 'approve' : 'warn'}
            action={
              <Link
                to={`/meenoes/${id}/mandate`} data-testid="open-mandate"
                className={buttonClass(mine.locked ? 'secondary' : 'primary')}
              >
                {mine.locked ? 'View my mandate' : 'Set my mandate'}
              </Link>
            }
          >
            {mine.locked
              ? <>Your mandate is locked. Waiting for the others: <span className="tabular-nums">{locked} of {m.participants.length}</span> locked.</>
              : <><strong className="font-semibold">Your mandate is not locked.</strong> Set what your agent argues for, then lock it. At the start time, unlocked mandates are locked as they are.</>}
          </Notice>
        )}
        {isOwner && (m.status === 'setup' || m.status === 'locked') && (
          <Notice
            tone="neutral"
            action={
              <div className="flex flex-wrap gap-2">
                {m.status === 'setup' && (
                  <Button onClick={() => lockAll.mutate()} disabled={lockAll.isPending} data-testid="lock-all">
                    <Lock aria-hidden className="h-4 w-4" strokeWidth={1.75} />Lock all mandates
                  </Button>
                )}
                <Button variant="primary" onClick={() => start.mutate()} disabled={start.isPending || m.decision_summaries.length === 0} data-testid="start-now">Start now</Button>
              </div>
            }
          >
            {m.status === 'setup' ? <><span className="tabular-nums">{locked} of {m.participants.length}</span> mandates locked.</> : 'All mandates are locked.'}{' '}
            As the owner you can run the Meenoe now instead of waiting for the start time.
          </Notice>
        )}
        <ErrorNote error={lockAll.error ?? start.error} />
      </div>

      <div className="mt-12 grid gap-x-12 gap-y-12 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-12">
          <Section title="Decisions">
            <ul className="divide-y divide-rule border-b border-rule">
              {m.decision_summaries.map((d) => {
                const s = decisionState(d.status, d.phase)
                const decider = m.participants.find((p) => p.user_id === d.decider_id)
                return (
                  <li key={d.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-4">
                    <div className="min-w-0">
                      {live
                        ? <Link to={`/meenoes/${id}/room?d=${d.id}`} className="font-serif text-heading font-medium text-ink hover:underline">{d.title}</Link>
                        : <div className="font-serif text-heading font-medium text-ink">{d.title}</div>}
                      <div className="text-caption text-muted">Decider: {decider?.name}</div>
                    </div>
                    <Badge tone={s.tone}>{s.label}</Badge>
                  </li>
                )
              })}
              {m.decision_summaries.length === 0 && <li className="py-4 text-body text-muted">No decisions yet.</li>}
            </ul>
          </Section>
          {m.agenda.length > 0 && (
            <Section title="Agenda">
              <ol className="list-decimal space-y-1 pl-6 text-body text-ink marker:text-muted marker:tabular-nums">
                {m.agenda.map((a, i) => <li key={i} className="pl-2">{a}</li>)}
              </ol>
            </Section>
          )}
        </div>
        <div className="space-y-12">
          <Section title="Constraints" description="Set by the owner. Enforced by the runtime, not by prompt.">
            <ul className="divide-y divide-rule border-b border-rule text-body" data-testid="constraints">
              {m.constraints.map((c, i) => (
                <li key={i} className="flex gap-2 py-2 text-ink">
                  <Scale aria-hidden className="mt-1 h-4 w-4 shrink-0 text-muted" strokeWidth={1.75} />{c.label}
                </li>
              ))}
              {m.constraints.length === 0 && <li className="py-2 text-muted">None.</li>}
            </ul>
          </Section>
          <Section title="Participants">
            <ul className="divide-y divide-rule border-b border-rule" data-testid="participants">
              {m.participants.map((p) => (
                <li key={p.user_id} className="flex items-center gap-4 py-2">
                  <Avatar name={p.name} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-body font-medium text-ink">
                      {p.name}{p.user_id === m.owner_id && <span className="ml-2 text-caption font-normal text-muted">owner</span>}
                    </div>
                    <div className="truncate text-caption text-muted">{p.authority_level}{p.roles.length > 0 && ` · ${p.roles.join(', ')}`}</div>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <Badge tone={p.locked ? 'approve' : p.configured ? 'ink' : 'neutral'}>{p.locked ? 'locked' : p.configured ? 'ready' : 'not set'}</Badge>
                    {p.agent_state === 'frozen' && <Badge tone="warn">frozen</Badge>}
                  </div>
                </li>
              ))}
            </ul>
            {isOwner && m.status === 'setup' && invitable.length > 0 && (
              <form className="mt-4 space-y-2" onSubmit={(e) => { e.preventDefault(); if (inviteId) invite.mutate() }}>
                <div className="text-caption font-semibold text-ink">Invite someone</div>
                <Select value={inviteId} onChange={(e) => setInviteId(e.target.value)} aria-label="Invite">
                  <option value="">Choose a person…</option>
                  {invitable.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                </Select>
                <div className="flex gap-2">
                  <Select value={level} onChange={(e) => setLevel(e.target.value as Authority)} aria-label="Authority">
                    <option value="consulted">Consulted</option><option value="decider">Decider</option><option value="informed">Informed</option>
                  </Select>
                  <Button type="submit" disabled={!inviteId || invite.isPending}>Add</Button>
                </div>
                <ErrorNote error={invite.error} />
              </form>
            )}
          </Section>
        </div>
      </div>
    </div>
  )
}
