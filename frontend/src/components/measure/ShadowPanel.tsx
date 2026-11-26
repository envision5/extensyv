import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Notice, Select } from '../ui'
import { comparisonState } from '../../lib/measure'
import type { Decision, ShadowComparison } from '../../types'

const NONE = '__none__'

function Row({ meenoeId, c, decision, canRecord }: { meenoeId: string; c: ShadowComparison; decision?: Decision; canRecord: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [pick, setPick] = useState('')
  const save = useMutation({
    mutationFn: () => api.recordShadow(meenoeId, c.decision_id, pick === NONE ? null : pick),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['shadow', meenoeId] }),
  })
  const label = (id: string | null) => (id === null ? t('shadow.noneOfThem') : decision?.options.find((o) => o.id === id)?.label ?? id)
  const state = comparisonState(c)
  return (
    <li className="space-y-2 px-4 py-3" data-testid={`shadow-row-${c.decision_id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-fg">{c.title}</span>
        <Badge tone={state === 'matched' ? 'success' : state === 'differed' ? 'warning' : 'neutral'} dot={false} data-testid="shadow-state">{t(`shadow.state.${state}`)}</Badge>
      </div>
      {c.recorded ? (
        <p className="text-sm text-muted">
          {t('shadow.realDecided', { option: label(c.real_option_id) })}{' '}
          {c.recorded_before_card ? t('shadow.beforeCard') : t('shadow.afterCard')}
          {c.card_kind && c.recommended_option_id && <> {t('shadow.cardRecommended', { option: label(c.recommended_option_id) })}</>}
          {c.card_kind === 'disagreement' && <> {t('shadow.cardSplit')}</>}
        </p>
      ) : canRecord ? (
        <div className="flex flex-wrap items-end gap-2">
          <Select value={pick} onChange={(e) => setPick(e.target.value)} aria-label={t('shadow.pickLabel', { title: c.title })} className="w-64" data-testid="shadow-pick">
            <option value="">{t('shadow.pick')}</option>
            {decision?.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            <option value={NONE}>{t('shadow.noneOfThem')}</option>
          </Select>
          <Button size="sm" variant="primary" disabled={!pick} loading={save.isPending} onClick={() => save.mutate()} data-testid="shadow-record">{t('shadow.record')}</Button>
          <p className="basis-full text-xs text-muted">{t('shadow.once')}</p>
        </div>
      ) : <p className="text-sm text-muted">{t('shadow.waitingOwner')}</p>}
      <ErrorNote error={save.error} />
    </li>
  )
}

/** On a shadow Meenoe: the reminder that nothing here is acted on, and where the owner writes down what the real meeting decided. */
export function ShadowPanel({ meenoeId, isOwner, me }: { meenoeId: string; isOwner: boolean; me: string }) {
  const { t } = useTranslation()
  const view = useQuery({ queryKey: ['shadow', meenoeId], queryFn: () => api.shadow(meenoeId), refetchInterval: 20_000 })
  const decisions = useQuery({ queryKey: ['decisions', meenoeId], queryFn: () => api.decisions(meenoeId) })
  return (
    <section aria-label={t('shadow.title')} className="space-y-3" data-testid="shadow-panel">
      <Notice tone="info">
        <span className="font-medium">{t('shadow.title')}.</span> <span className="text-muted">{t('shadow.lead')}</span>
      </Notice>
      {view.data && view.data.comparisons.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {view.data.comparisons.map((c) => {
            const d = decisions.data?.find((x) => x.id === c.decision_id)
            return <Row key={c.decision_id} meenoeId={meenoeId} c={c} decision={d} canRecord={isOwner || d?.decider_id === me} />
          })}
        </ul>
      )}
    </section>
  )
}
