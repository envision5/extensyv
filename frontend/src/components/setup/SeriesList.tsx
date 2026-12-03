import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote } from '../ui'
import { formatLabel } from '../../lib/format'
import { locale } from '../../i18n'

/** The owner's recurring Extensyvs: when the next one is created, and pause, skip or stop. What was already created stays. */
export function SeriesList() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['series'], queryFn: api.series })
  const [confirm, setConfirm] = useState<string | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ['series'] })
  const act = useMutation({
    mutationFn: async (v: { id: string; what: 'pause' | 'resume' | 'skip' | 'remove' }): Promise<void> => {
      if (v.what === 'pause') await api.pauseSeries(v.id)
      else if (v.what === 'resume') await api.resumeSeries(v.id)
      else if (v.what === 'skip') await api.skipSeries(v.id)
      else await api.deleteSeries(v.id)
    },
    onSuccess: () => { setConfirm(null); refresh() },
  })
  if (!list.data?.length) return null
  return (
    <div data-testid="series-list">
      <ul className="divide-y divide-border rounded-md border border-border">
        {list.data.map((s) => (
          <li key={s.id} className="space-y-1.5 px-3 py-2.5 text-base" data-testid={`series-${s.id}`}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-fg">{s.title}</span>
              <Badge dot={false}>{formatLabel(s.format)}</Badge>
              {!s.active && <Badge tone="warning">{t('setup.series.paused')}</Badge>}
              {s.last_error && <Badge tone="danger">{t('setup.series.failing')}</Badge>}
            </div>
            <p className="text-sm text-muted">
              {s.describe}. {s.active ? t('setup.series.next', { when: new Date(s.next_start).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' }), hours: s.lead_hours }) : t('setup.series.pausedHint')}
              {s.last_extensyv_id && <> <Link className="underline" to={`/extensyvs/${s.last_extensyv_id}`}>{t('setup.series.latest')}</Link></>}
            </p>
            {s.last_error && <p className="text-sm text-danger">{s.last_error}</p>}
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => act.mutate({ id: s.id, what: s.active ? 'pause' : 'resume' })}>{s.active ? t('setup.series.pause') : t('setup.series.resume')}</Button>
              {s.active && <Button size="sm" onClick={() => act.mutate({ id: s.id, what: 'skip' })} data-testid={`series-skip-${s.id}`}>{t('setup.series.skip')}</Button>}
              {confirm === s.id
                ? <Button size="sm" variant="danger" onClick={() => act.mutate({ id: s.id, what: 'remove' })} data-testid={`series-confirm-${s.id}`}>{t('setup.series.confirmRemove')}</Button>
                : <Button size="sm" variant="ghost" onClick={() => setConfirm(s.id)} data-testid={`series-remove-${s.id}`}>{t('setup.series.remove')}</Button>}
            </div>
          </li>
        ))}
      </ul>
      <ErrorNote error={act.error} />
    </div>
  )
}
