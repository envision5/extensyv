import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, useMe } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { Avatar, Badge, Button, Empty, Panel } from '../components/ui'
import People from '../components/People'
import { decisionState, meenoeTone, when } from '../lib/format'

export default function Home() {
  const me = useMe().data
  const userId = me?.user.id
  const poll = usePollWhenOffline()
  const { data, isLoading } = useQuery({ queryKey: ['meenoes', userId], queryFn: api.meenoes, refetchInterval: poll })

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Meenoes</h1>
          <p className="text-sm text-slate-500">Meetings where your agent does the talking and you make the decisions.</p>
        </div>
        {me?.membership.role !== 'auditor' && (
          <Link to="/meenoes/new"><Button variant="primary" data-testid="new-meenoe">New Meenoe</Button></Link>
        )}
      </div>

      {isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {data && data.length === 0 && (
        <Empty>
          No Meenoes yet. Create one, or run <code className="rounded bg-slate-100 px-1">python -m app.cli seed-demo</code> in
          <code className="ml-1 rounded bg-slate-100 px-1">backend/</code> for the demo.
        </Empty>
      )}
      <ul className="grid gap-4 md:grid-cols-2">
        {data?.map((m) => (
          <li key={m.id}>
            <Link to={`/meenoes/${m.id}`} className="block rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200 transition hover:ring-indigo-300" data-testid="meenoe-item">
              <div className="flex items-start justify-between gap-3">
                <h2 className="font-semibold text-slate-900">{m.title}</h2>
                <Badge tone={meenoeTone[m.status]}>{m.status}</Badge>
              </div>
              <p className="mt-1 line-clamp-2 text-sm text-slate-500">{m.objective || 'No objective set.'}</p>
              <div className="mt-3 flex items-center gap-1">
                {m.participants.map((p) => <Avatar key={p.user_id} name={p.name} />)}
                <span className="ml-2 text-xs text-slate-500">Starts {when(m.start_time)} · {m.duration_minutes} min</span>
              </div>
              {m.decision_summaries.length > 0 && (
                <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3">
                  {m.decision_summaries.map((d) => {
                    const s = decisionState(d.status, d.phase)
                    return (
                      <li key={d.id} className="flex items-center justify-between text-sm">
                        <span className="truncate text-slate-700">{d.title}</span>
                        <Badge tone={s.tone}>{s.label}</Badge>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Link>
          </li>
        ))}
      </ul>

      <Panel title="People">
        <p className="text-sm text-slate-500">Everyone in {me?.org.name ?? 'your organization'} you can invite. Each person has one advocate agent.</p>
        <People />
      </Panel>
    </div>
  )
}
