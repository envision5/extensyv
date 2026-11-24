import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Empty, ErrorNote, Panel } from '../../components/ui'

const n = (v: number) => v.toLocaleString()

export default function UsagePage() {
  const usage = useQuery({ queryKey: ['usage'], queryFn: api.usage })
  const budget = usage.data?.budget
  return (
    <Panel title="LLM usage">
      <ErrorNote error={usage.error} />
      {usage.data && (
        <>
          <p className="mb-3 text-sm text-slate-500" data-testid="usage-budget">
            Monthly call budget: {budget ? n(budget) : 'no limit'}.
          </p>
          {usage.data.months.length === 0 ? <Empty>No model calls recorded yet.</Empty> : (
            <table className="w-full text-sm" data-testid="usage-table">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="pb-2 font-medium">Month</th><th className="pb-2 text-right font-medium">Calls</th><th className="pb-2 text-right font-medium">Prompt tokens</th><th className="pb-2 text-right font-medium">Completion tokens</th><th className="pb-2 pl-4 font-medium">By station</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {usage.data.months.map((m) => (
                  <tr key={m.month}>
                    <td className="py-2 pr-3 font-medium">{m.month}</td>
                    <td className="py-2 pr-3 text-right">
                      {n(m.calls)}
                      {budget ? <span className="ml-1 text-xs text-slate-400">({Math.round((m.calls / budget) * 100)}%)</span> : null}
                    </td>
                    <td className="py-2 pr-3 text-right">{n(m.prompt_tokens)}</td>
                    <td className="py-2 pr-3 text-right">{n(m.completion_tokens)}</td>
                    <td className="py-2 pl-4 text-xs text-slate-500">
                      {Object.entries(m.by_station).map(([k, v]) => `${k}: ${n(v)}`).join(' · ') || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Panel>
  )
}
