import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, useUserId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { Avatar, Badge, Button, ErrorNote, Panel, Select } from '../components/ui'
import { decisionState, meenoeTone, when } from '../lib/format'
import type { Authority } from '../types'

const STAGES = ['setup', 'locked', 'running', 'closed'] as const

export default function MeenoePage() {
  const { id = '' } = useParams()
  const me = useUserId()!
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
  if (!m) return <p className="text-sm text-slate-500">Loading…</p>

  const isOwner = m.owner_id === me
  const mine = m.participants.find((p) => p.user_id === me)
  const locked = m.participants.filter((p) => p.locked).length
  const invitable = users.data?.filter((u) => !m.participants.some((p) => p.user_id === u.id)) ?? []
  const live = m.status === 'running' || m.status === 'closed'

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-semibold text-slate-900" data-testid="meenoe-title">{m.title}</h1>
            <Badge tone={meenoeTone[m.status]} data-testid="meenoe-status">{m.status}</Badge>
          </div>
          <p className="mt-1 max-w-2xl text-sm text-slate-600">{m.objective}</p>
          <p className="mt-1 text-xs text-slate-500">Starts {when(m.start_time)} · {m.duration_minutes} min · owner {m.participants.find((p) => p.user_id === m.owner_id)?.name}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {live && <Link to={`/meenoes/${id}/room`}><Button variant="primary" data-testid="open-room">Open room</Button></Link>}
          <Link to={`/meenoes/${id}/ledger`}><Button>Ledger</Button></Link>
        </div>
      </div>

      <ol className="flex items-center gap-2 text-xs font-medium" aria-label="Lifecycle">
        {STAGES.map((s, i) => {
          const at = STAGES.indexOf(m.status)
          return (
            <li key={s} className="flex flex-1 items-center gap-2">
              <span className={`flex h-6 w-6 items-center justify-center rounded-full ${i <= at ? 'bg-indigo-600 text-white' : 'bg-slate-200 text-slate-500'}`}>{i + 1}</span>
              <span className={i <= at ? 'text-slate-900' : 'text-slate-400'}>{s === 'setup' ? 'Set mandates' : s === 'locked' ? 'Locked' : s === 'running' ? 'Deliberating' : 'Closed'}</span>
              {i < STAGES.length - 1 && <span className="h-px flex-1 bg-slate-200" />}
            </li>
          )
        })}
      </ol>

      {m.status === 'setup' && mine && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-indigo-50 p-4 ring-1 ring-indigo-200">
          <div className="text-sm text-indigo-900">
            {mine.locked
              ? <>Your mandate is locked. Waiting for the others ({locked}/{m.participants.length} locked).</>
              : <>Set your agent's mandate, then lock it. At the start time unlocked mandates are locked as they are.</>}
          </div>
          <div className="flex gap-2">
            <Link to={`/meenoes/${id}/mandate`}><Button variant={mine.locked ? 'secondary' : 'primary'} data-testid="open-mandate">{mine.locked ? 'View my mandate' : 'Set my mandate'}</Button></Link>
          </div>
        </div>
      )}

      {isOwner && (m.status === 'setup' || m.status === 'locked') && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-white p-4 ring-1 ring-slate-200">
          <div className="text-sm text-slate-600">
            {m.status === 'setup' ? `${locked}/${m.participants.length} mandates locked.` : 'All mandates are locked.'} You can run the Meenoe now instead of waiting for the start time.
          </div>
          <div className="flex gap-2">
            {m.status === 'setup' && <Button onClick={() => lockAll.mutate()} disabled={lockAll.isPending} data-testid="lock-all">Lock all mandates</Button>}
            <Button variant="primary" onClick={() => start.mutate()} disabled={start.isPending || m.decision_summaries.length === 0} data-testid="start-now">Start now</Button>
          </div>
        </div>
      )}
      <ErrorNote error={lockAll.error ?? start.error} />

      <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
        <div className="space-y-6">
          <Panel title="Decisions">
            <ul className="divide-y divide-slate-100">
              {m.decision_summaries.map((d) => {
                const s = decisionState(d.status, d.phase)
                const decider = m.participants.find((p) => p.user_id === d.decider_id)
                return (
                  <li key={d.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                    <div>
                      <div className="font-medium text-slate-900">{d.title}</div>
                      <div className="text-xs text-slate-500">Decider: {decider?.name}</div>
                    </div>
                    <Badge tone={s.tone}>{s.label}</Badge>
                  </li>
                )
              })}
              {m.decision_summaries.length === 0 && <li className="py-2 text-sm text-slate-400">No decisions yet.</li>}
            </ul>
          </Panel>
          {m.agenda.length > 0 && (
            <Panel title="Agenda"><ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">{m.agenda.map((a, i) => <li key={i}>{a}</li>)}</ol></Panel>
          )}
        </div>

        <div className="space-y-6">
          <Panel title="Constraints set by the owner">
            <ul className="space-y-2 text-sm" data-testid="constraints">
              {m.constraints.map((c, i) => (
                <li key={i} className="flex gap-2 text-slate-700"><span aria-hidden className="text-indigo-500">▪</span>{c.label}</li>
              ))}
              {m.constraints.length === 0 && <li className="text-slate-400">None.</li>}
            </ul>
            <p className="mt-3 text-xs text-slate-400">Enforced by the runtime, not by prompt.</p>
          </Panel>
          <Panel title="Participants">
            <ul className="space-y-2.5" data-testid="participants">
              {m.participants.map((p) => (
                <li key={p.user_id} className="flex items-center gap-2.5 text-sm">
                  <Avatar name={p.name} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium text-slate-900">{p.name}{p.user_id === m.owner_id && <span className="ml-1 text-xs font-normal text-slate-400">owner</span>}</div>
                    <div className="truncate text-xs text-slate-500">{p.authority_level}{p.roles.length > 0 && ` · ${p.roles.join(', ')}`}</div>
                  </div>
                  {p.agent_state === 'frozen' && <Badge tone="violet">frozen</Badge>}
                  <Badge tone={p.locked ? 'green' : p.configured ? 'sky' : 'slate'}>{p.locked ? 'locked' : p.configured ? 'ready' : 'not set'}</Badge>
                </li>
              ))}
            </ul>
            {isOwner && m.status === 'setup' && invitable.length > 0 && (
              <div className="mt-4 flex gap-2 border-t border-slate-100 pt-4">
                <Select value={inviteId} onChange={(e) => setInviteId(e.target.value)} aria-label="Invite">
                  <option value="">Invite…</option>
                  {invitable.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                </Select>
                <Select value={level} onChange={(e) => setLevel(e.target.value as Authority)} className="!w-32" aria-label="Authority">
                  <option value="consulted">Consulted</option><option value="decider">Decider</option><option value="informed">Informed</option>
                </Select>
                <Button disabled={!inviteId || invite.isPending} onClick={() => invite.mutate()}>Add</Button>
              </div>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}
