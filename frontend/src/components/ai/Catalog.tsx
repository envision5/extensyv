import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Input, Switch } from '../ui'
import { byKind, LANG_RE, VOICE_RE } from '../../lib/ai'
import { CATALOG_KEY } from './Providers'
import type { AiCheck, CatalogModel } from '../../types'

function Result({ r }: { r: AiCheck | undefined }) {
  const { t } = useTranslation()
  if (!r) return null
  return (
    <span role="status" data-testid="check-result" className={r.ok ? 'text-sm text-success' : 'text-sm text-danger'}>
      {r.ok ? [t('ai.check.ok'), r.ms ? t('ai.check.ms', { count: r.ms }) : '', r.heard ? t('ai.check.heard', { text: r.heard }) : '', r.bytes ? t('ai.check.bytes', { count: r.bytes }) : ''].filter(Boolean).join(' · ')
        : `${t('ai.check.failed')}${r.error ? `: ${r.error}` : ''}`}
    </span>
  )
}

function Row({ m }: { m: CatalogModel }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [result, setResult] = useState<AiCheck>()
  const [option, setOption] = useState(m.options.language ?? m.options.voice ?? '')
  const refresh = () => qc.invalidateQueries({ queryKey: CATALOG_KEY })
  const patch = useMutation({ mutationFn: (b: Parameters<typeof api.patchModel>[1]) => api.patchModel(m.id, b), onSuccess: refresh })
  const remove = useMutation({ mutationFn: () => api.deleteModel(m.id), onSuccess: refresh })
  const check = useMutation({ mutationFn: () => api.checkModel(m.id), onSuccess: setResult, onError: (e) => setResult({ ok: false, error: (e as Error).message }) })
  const optKey = m.kind === 'stt' ? 'language' : 'voice'
  const optBad = option !== '' && !(m.kind === 'stt' ? LANG_RE : VOICE_RE).test(option)
  const optChanged = option !== (m.options[optKey] ?? '')
  return (
    <li className="space-y-1.5 px-3 py-2" data-testid={`model-${m.id}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="min-w-0 flex-1"><span className="font-mono text-sm text-fg">{m.model_id}</span> <span className="text-sm text-muted">{m.provider_name}</span></span>
        {m.in_use > 0 && <Badge dot={false} data-testid="in-use">{t('ai.catalog.inUse', { count: m.in_use })}</Badge>}
        {m.kind === 'text' && <Switch checked={m.user_selectable} disabled={!m.enabled} onCheckedChange={(v) => patch.mutate({ user_selectable: v })} label={t('ai.catalog.offer')} data-testid={`offer-${m.id}`} />}
        <Switch checked={m.enabled} onCheckedChange={(v) => patch.mutate({ enabled: v })} label={t('ai.catalog.on')} data-testid={`on-${m.id}`} />
        <Button size="sm" variant="ghost" loading={check.isPending} onClick={() => check.mutate()} data-testid={`test-${m.id}`}>{t('ai.check.test')}</Button>
        <Button size="sm" variant="ghost" disabled={m.in_use > 0} title={m.in_use > 0 ? t('ai.catalog.inUseHint') : undefined} loading={remove.isPending}
          onClick={() => remove.mutate()} data-testid={`delete-${m.id}`}>{t('ai.catalog.remove')}</Button>
      </div>
      {m.kind !== 'text' && (
        <div className="flex items-center gap-2">
          <Input value={option} onChange={(e) => setOption(e.target.value)} placeholder={m.kind === 'stt' ? t('ai.catalog.language') : t('ai.catalog.voice')} aria-label={m.kind === 'stt' ? t('ai.catalog.language') : t('ai.catalog.voice')}
            aria-invalid={optBad} maxLength={64} className="max-w-48" data-testid={`option-${m.id}`} />
          <Button size="sm" disabled={!optChanged || optBad} onClick={() => patch.mutate({ options: option ? { [optKey]: option } : {} })} data-testid={`option-save-${m.id}`}>{t('common.save')}</Button>
        </div>
      )}
      <Result r={result} />
      <ErrorNote error={patch.error ?? remove.error} />
    </li>
  )
}

/** The models the organization offers, by what they are for. Switch one off and nothing new uses it; one in use cannot be removed. */
export function Catalog() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: CATALOG_KEY, queryFn: api.catalog })
  if (q.error) return <ErrorNote error={q.error} />
  const groups = byKind(q.data ?? [])
  if (groups.length === 0) return <p className="text-sm text-muted" data-testid="catalog-empty">{t('ai.catalog.empty')}</p>
  return (
    <div className="space-y-5" data-testid="catalog">
      {groups.map((g) => (
        <section key={g.kind} aria-labelledby={`k-${g.kind}`}>
          <h3 id={`k-${g.kind}`} className="text-base font-medium text-fg">{t(`ai.kind.${g.kind}`)}</h3>
          <p className="mb-2 text-sm text-muted">{t(`ai.catalog.body.${g.kind}`)}</p>
          <ul className="divide-y divide-border rounded-md border border-border">{g.models.map((m) => <Row key={m.id} m={m} />)}</ul>
        </section>
      ))}
    </div>
  )
}
