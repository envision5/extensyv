import { useQuery } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { EmptyState, ErrorNote, Section, TABLE, TBODY, TD, TH, THEAD } from '../../components/ui'
import { monthLabel, num } from '../../lib/format'

const n = (v: number) => num(v)

export default function UsagePage() {
  const { t } = useTranslation()
  const usage = useQuery({ queryKey: ['usage'], queryFn: api.usage })
  const budget = usage.data?.budget
  return (
    <Section title={t('admin.usage.title')} description={t('admin.usage.lead')}>
      <ErrorNote error={usage.error} />
      {usage.data && (
        <>
          <p className="mb-6 text-base text-fg" data-testid="usage-budget">
            <Trans i18nKey="admin.usage.budget" values={{ budget: budget ? n(budget) : t('admin.usage.noLimit') }} components={{ b: <span className="font-semibold tabular-nums" /> }} />
          </p>
          {usage.data.months.length === 0 ? <EmptyState title={t('admin.usage.empty')} /> : (
            <div className="overflow-x-auto">
              <table className={TABLE} data-testid="usage-table">
                <thead className={THEAD}>
                  <tr><th className={TH}>{t('admin.usage.col.month')}</th><th className={`${TH} text-right`}>{t('admin.usage.col.calls')}</th><th className={`${TH} text-right`}>{t('admin.usage.col.prompt')}</th><th className={`${TH} text-right`}>{t('admin.usage.col.completion')}</th><th className={`${TH} pl-4`}>{t('admin.usage.col.station')}</th></tr>
                </thead>
                <tbody className={TBODY}>
                  {usage.data.months.map((m) => (
                    <tr key={m.month}>
                      <td className={`${TD} font-medium tabular-nums`}><time dateTime={m.month}>{monthLabel(m.month)}</time></td>
                      <td className={`${TD} text-right tabular-nums`}>
                        {n(m.calls)}
                        {budget ? <span className="ml-2 text-sm text-muted">({num(m.calls / budget, { style: 'percent', maximumFractionDigits: 0 })})</span> : null}
                      </td>
                      <td className={`${TD} text-right tabular-nums`}>{n(m.prompt_tokens)}</td>
                      <td className={`${TD} text-right tabular-nums`}>{n(m.completion_tokens)}</td>
                      <td className={`${TD} pl-4 text-sm text-muted tabular-nums`}>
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