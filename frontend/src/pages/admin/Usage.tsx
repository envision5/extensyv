import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { EmptyState, ErrorNote, Section, TABLE, TBODY, TD, TH, THEAD } from '../../components/ui'

const n = (v: number) => v.toLocaleString()

export default function UsagePage() {
  const usage = useQuery({ queryKey: ['usage'], queryFn: api.usage })
  const budget = usage.data?.budget
  return (
    <Section title="LLM usage" description="Model calls per calendar month, counted against the organization's budget.">
      <ErrorNote error={usage.error} />
      {usage.data && (
        <>
          <p className="mb-6 text-body text-ink" data-testid="usage-budget">
            Monthly call budget: <span className="font-semibold tabular-nums">{budget ? n(budget) : 'no limit'}</span>.
          </p>
          {usage.data.months.length === 0 ? <EmptyState title="No model calls recorded yet" /> : (
            <div className="overflow-x-auto">
              <table className={TABLE} data-testid="usage-table">
                <thead className={THEAD}>
                  <tr><th className={TH}>Month</th><th className={`${TH} text-right`}>Calls</th><th className={`${TH} text-right`}>Prompt tokens</th><th className={`${TH} text-right`}>Completion tokens</th><th className={`${TH} pl-4`}>By station</th></tr>
                </thead>
                <tbody className={TBODY}>
                  {usage.data.months.map((m) => (
                    <tr key={m.month}>
                      <td className={`${TD} font-medium tabular-nums`}>{m.month}</td>
                      <td className={`${TD} text-right tabular-nums`}>
                        {n(m.calls)}
                        {budget ? <span className="ml-2 text-caption text-muted">({Math.round((m.calls / budget) * 100)}%)</span> : null}
                      </td>
                      <td className={`${TD} text-right tabular-nums`}>{n(m.prompt_tokens)}</td>
                      <td className={`${TD} text-right tabular-nums`}>{n(m.completion_tokens)}</td>
                      <td className={`${TD} pl-4 text-caption text-muted tabular-nums`}>
                        {Object.entries(m.by_station).map(([k, v]) => `${k}: ${n(v)}`).join(' · ') || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Section>
  )
}