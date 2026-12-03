import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Panel, PanelHeader } from '../ui'
import { duration, evidence, percent } from '../../lib/measure'
import { formatLabel } from '../../lib/format'
import type { TypeInsight } from '../../types'

function Pct({ rate }: { rate: number | null | undefined }) {
  const { t } = useTranslation()
  const p = percent(rate)
  return <span className="tabular-nums">{p === null ? t('measure.none') : `${p}%`}</span>
}

function NotYet({ row, what }: { row: Pick<TypeInsight, 'closed' | 'needed' | 'measured'>; what: string }) {
  const { t } = useTranslation()
  const e = evidence(row)
  return <span className="text-muted" data-testid="not-yet">{t('measure.notYet', { have: e.have, needed: e.needed, what })}</span>
}

/** Insights by meeting type. A type shows rates only once it has enough closed decisions; until then it says how many it has. */
export function TypeInsightsPanel() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['type-insights'], queryFn: api.typeInsights, retry: false })
  if (q.isPending || q.error || !q.data || q.data.types.length === 0) return null
  return (
    <Panel data-testid="type-insights">
      <PanelHeader title={t('measure.title')} />
      <p className="px-4 pt-3 text-sm text-muted">{t('measure.lead', { count: q.data.min_evidence })}</p>
      <div className="divide-y divide-border">
        {q.data.types.map((r) => (
          <section key={r.format} className="px-4 py-3" data-testid={`type-${r.format}`} aria-label={formatLabel(r.format)}>
            <h3 className="text-base font-medium text-fg">{formatLabel(r.format)}</h3>
            {!r.measured ? (
              <p className="mt-1 text-sm"><NotYet row={r} what={t(`measure.evidence.${r.format === 'decision' || r.format === 'governance' || r.format === 'incident' ? 'decisions' : 'extensyvs'}`)} /></p>
            ) : (
              <dl className="mt-1 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
                <div><dt className="text-xs text-muted">{t('measure.agreement')}</dt><dd className="text-fg"><Pct rate={r.agreement_rate} />
                  {r.recommendation_share != null && r.recommendation_share < 1 && <span className="text-muted"> · {t('measure.split', { percent: percent(1 - r.recommendation_share) })}</span>}</dd></div>
                <div><dt className="text-xs text-muted">{t('measure.returned')}</dt><dd className="text-fg tabular-nums">{(() => { const d = duration(r.minutes_returned ?? 0); return t(`measure.units.${d.unit}`, { count: d.value }) })()}</dd></div>
                <div><dt className="text-xs text-muted">{t('measure.flows')}</dt><dd className="text-fg">{r.flows && r.flows.started > 0 ? <><Pct rate={r.flows.completion_rate} /> <span className="text-muted">({r.flows.done}/{r.flows.started})</span></> : t('measure.none')}</dd></div>
                <div><dt className="text-xs text-muted">{t('measure.pings')}</dt><dd className="text-fg">
                  {(r.ping_response ?? []).length === 0 ? t('measure.none') : (
                    <ul>{r.ping_response!.map((p) => (
                      <li key={p.channel} className="tabular-nums">{t(`measure.channels.${p.channel}`, { defaultValue: p.channel })}: {p.median_minutes === null ? t('measure.fewAnswers', { count: p.answered }) : t('measure.units.min', { count: Math.round(p.median_minutes) })}</li>
                    ))}</ul>
                  )}</dd></div>
              </dl>
            )}
            {r.measured && r.mandates && r.mandates.decisions > 0 && (
              <p className="mt-2 text-sm text-muted" data-testid={`mandates-${r.format}`}>
                {r.mandates.recorded > 0 && t('measure.mandates', { full: r.mandates.all_written, recorded: r.mandates.recorded })}
                {r.mandates.recorded < r.mandates.decisions && <>{r.mandates.recorded > 0 ? ' ' : ''}{t('measure.mandatesOlder', { count: r.mandates.decisions - r.mandates.recorded })}</>}
                {r.mandates.share != null && r.mandates.share < 0.5 && <> {t('measure.mandatesLow')}</>}
              </p>
            )}
            {r.measured && r.live && r.live.extensyvs > 0 && (
              <p className="mt-2 text-sm text-muted" data-testid={`live-${r.format}`}>
                {t('measure.live', { agents: r.live.by_agents, people: r.live.by_people, total: r.live.extensyvs })} {t('measure.liveCaveat')}
              </p>
            )}
            {r.shadow.extensyvs > 0 && (
              <p className="mt-2 text-sm text-muted" data-testid={`shadow-${r.format}`}>
                {r.shadow.measured
                  ? <>{t('measure.shadow.agreement', { compared: r.shadow.compared })} <span className="text-fg"><Pct rate={r.shadow.agreement_rate} /></span>{r.shadow.before_card_share != null && <> · {t('measure.shadow.beforeCard', { percent: percent(r.shadow.before_card_share) })}</>}</>
                  : t('measure.shadow.notYet', { have: r.shadow.compared, needed: r.shadow.needed })}
              </p>
            )}
          </section>
        ))}
      </div>
    </Panel>
  )
}
