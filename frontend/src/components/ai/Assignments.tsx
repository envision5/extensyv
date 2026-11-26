import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Notice, Select, Switch } from '../ui'
import { choosable, groupStations, numberOrNull, ref, stationChoice, stationInputs, stationModels } from '../../lib/ai'
import { CATALOG_KEY } from './Providers'
import type { AiCheck, AiSettings, CatalogModel } from '../../types'

export const AI_KEY = ['org-ai']

function Result({ r }: { r: AiCheck | undefined }) {
  const { t } = useTranslation()
  if (!r) return null
  return (
    <span role="status" data-testid="check-result" className={r.ok ? 'text-sm text-success' : 'text-sm text-danger'}>
      {r.ok ? [t('ai.check.ok'), r.model, r.ms ? t('ai.check.ms', { count: r.ms }) : '', r.note].filter(Boolean).join(' · ') : `${t('ai.check.failed')}${r.error ? `: ${r.error}` : ''}`}
    </span>
  )
}

function ModelSelect({ id, value, onChange, models, empty, testid }: {
  id: string; value: string; onChange: (v: string) => void; models: CatalogModel[]; empty: string; testid: string
}) {
  const { t } = useTranslation()
  const c = stationChoice(value, models)
  return (
    <Select id={id} value={c.selected} onChange={(e) => onChange(e.target.value)} data-testid={testid} aria-invalid={c.gone}>
      <option value="">{empty}</option>
      {models.map((m) => <option key={m.id} value={ref(m.id)}>{m.label !== m.model_id ? `${m.label} (${m.model_id})` : m.model_id} · {m.provider_name}</option>)}
      {c.legacy && <option value={c.legacy}>{t('ai.assign.custom', { name: c.legacy })}</option>}
      {c.gone && <option value={value}>{t('ai.assign.gone')}</option>}
    </Select>
  )
}

function StationRow({ name, value, onChange, models, fallback }: { name: string; value: string; onChange: (v: string) => void; models: CatalogModel[]; fallback: string }) {
  const { t } = useTranslation()
  const [result, setResult] = useState<AiCheck>()
  const check = useMutation({ mutationFn: () => api.checkLlm(name), onSuccess: setResult, onError: (e) => setResult({ ok: false, error: (e as Error).message }) })
  return (
    <li className="grid items-center gap-x-3 gap-y-1 px-3 py-2 sm:grid-cols-[minmax(0,14rem)_minmax(0,1fr)_auto]" data-testid={`station-${name}`}>
      <label htmlFor={`m-${name}`} className="text-base text-fg">{t(`ai.station.${name}`)}</label>
      <ModelSelect id={`m-${name}`} value={value} onChange={onChange} models={models} empty={t('ai.assign.useDefault', { model: fallback })} testid={`model-${name}`} />
      <Button size="sm" variant="ghost" loading={check.isPending} onClick={() => check.mutate()} data-testid={`check-${name}`}>{t('ai.check.test')}</Button>
      {result && <div className="sm:col-span-3"><Result r={result} /></div>}
    </li>
  )
}

/** Which model each kind of call uses, and which models voice mode uses. Everything is chosen from the catalog above. */
export function Assignments({ ai }: { ai: AiSettings }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const catalog = useQuery({ queryKey: CATALOG_KEY, queryFn: api.catalog })
  const all = catalog.data ?? []
  const text = choosable(all, 'text')
  const [fallback, setFallback] = useState(ai.default_text_model_id ? ref(ai.default_text_model_id) : '')
  const [models, setModels] = useState(() => stationInputs(ai.stations))
  const [temperature, setTemperature] = useState(ai.temperature?.toString() ?? '')
  const [timeout, setTimeoutValue] = useState(ai.timeout_seconds?.toString() ?? '')
  const [enabled, setEnabled] = useState(ai.speech.enabled)
  const [stt, setStt] = useState(ai.speech.stt_model_id ?? '')
  const [tts, setTts] = useState(ai.speech.tts_model_id ?? '')
  const temp = numberOrNull(temperature, 0, 2)
  const secs = numberOrNull(timeout, 5, 600)
  const valid = temp !== undefined && secs !== undefined
  const defaultName = ai.default_model
  const save = useMutation({
    mutationFn: () => api.saveAiSettings({
      default_text_model_id: fallback ? fallback.replace('catalog:', '') : null, station_models: stationModels(models), temperature: temp, timeout_seconds: secs,
      speech_enabled: enabled, stt_model_id: stt || null, tts_model_id: tts || null,
    }),
    onSuccess: (a) => { qc.setQueryData(AI_KEY, a); qc.invalidateQueries({ queryKey: CATALOG_KEY }) },
  })
  const voice = (kind: 'stt' | 'tts') => choosable(all, kind)
  return (
    <form className="max-w-3xl space-y-8" onSubmit={(e) => { e.preventDefault(); if (valid) save.mutate() }} data-testid="assignments">
      <section className="space-y-4">
        <h3 className="text-base font-medium text-fg">{t('ai.assign.defaultTitle')}</h3>
        <p className="text-sm text-muted">{t('ai.assign.defaultBody')}</p>
        <p className="text-base text-fg" data-testid="default-model">
          {t('ai.models.default')} <span className="font-mono text-sm">{defaultName}</span>{' '}
          <Badge dot={false}>{ai.own_provider ? t('ai.models.yourProvider') : t('ai.models.platformProvider')}</Badge>
        </p>
        <Field label={t('ai.assign.defaultLabel')}>
          <ModelSelect id="default-text" value={fallback} onChange={setFallback} models={text} empty={t('ai.assign.providerDefault')} testid="default-text-model" />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('ai.models.temperature')} hint={t('ai.models.temperatureHint', { value: ai.platform.temperature })}>
            <Input inputMode="decimal" className="tabular-nums" value={temperature} onChange={(e) => setTemperature(e.target.value)}
              placeholder={String(ai.platform.temperature)} aria-invalid={temp === undefined} data-testid="ai-temperature" />
          </Field>
          <Field label={t('ai.models.timeout')} hint={t('ai.models.timeoutHint', { value: ai.platform.timeout_seconds })}>
            <Input inputMode="numeric" className="tabular-nums" value={timeout} onChange={(e) => setTimeoutValue(e.target.value)}
              placeholder={String(ai.platform.timeout_seconds)} aria-invalid={secs === undefined} data-testid="ai-timeout" />
          </Field>
        </div>
      </section>
      <section className="space-y-4">
        <h3 className="text-base font-medium text-fg">{t('ai.assign.stationsTitle')}</h3>
        <p className="text-sm text-muted">{t('ai.assign.stationsBody')}</p>
        {groupStations(ai.stations, ai.groups).map(({ group, stations }) => (
          <section key={group} aria-labelledby={`g-${group}`}>
            <h4 id={`g-${group}`} className="text-sm font-medium text-fg">{t(`ai.group.${group}.title`)}</h4>
            <p className="mb-2 text-sm text-muted">{t(`ai.group.${group}.body`)}</p>
            <ul className="divide-y divide-border rounded-md border border-border">
              {stations.map((s) => (
                <StationRow key={s.name} name={s.name} value={models[s.name] ?? ''} models={text} fallback={fallback ? t('ai.assign.theDefault') : defaultName}
                  onChange={(v) => setModels({ ...models, [s.name]: v })} />
              ))}
            </ul>
          </section>
        ))}
        <p className="text-sm text-muted">{t('ai.assign.agentsNote')}</p>
      </section>
      <section className="space-y-4">
        <h3 className="text-base font-medium text-fg">{t('ai.voice.title')}</h3>
        <p className="text-sm text-muted">{t('ai.voice.lead')}</p>
        <Switch checked={enabled} onCheckedChange={setEnabled} label={t('ai.voice.enabled')} description={t('ai.voice.enabledHint')} data-testid="speech-enabled" />
        <Notice tone="info">{ai.speech.platform_provider === 'openai' ? t('ai.voice.platformOn') : t('ai.voice.platformOff')}</Notice>
        <Field label={t('ai.voice.stt.title')} hint={t('ai.voice.stt.body')}>
          <Select value={stt} onChange={(e) => setStt(e.target.value)} data-testid="stt-model-select">
            <option value="">{ai.speech.platform_provider === 'openai' ? t('ai.voice.platformChoice') : t('ai.voice.none')}</option>
            {voice('stt').map((m) => <option key={m.id} value={m.id}>{m.model_id} · {m.provider_name}</option>)}
          </Select>
        </Field>
        <Field label={t('ai.voice.tts.title')} hint={t('ai.voice.tts.body')}>
          <Select value={tts} onChange={(e) => setTts(e.target.value)} data-testid="tts-model-select">
            <option value="">{ai.speech.platform_provider === 'openai' ? t('ai.voice.platformChoice') : t('ai.voice.none')}</option>
            {voice('tts').map((m) => <option key={m.id} value={m.id}>{m.model_id} · {m.provider_name}</option>)}
          </Select>
        </Field>
        <p className="text-sm text-muted">{t('ai.voice.privacy')}</p>
      </section>
      {!valid && <p className="text-sm text-danger" role="alert">{t('ai.models.invalidForm')}</p>}
      <ErrorNote error={save.error} />
      {save.isSuccess && <Notice tone="success" role="status">{t('admin.saved')}</Notice>}
      <Button type="submit" variant="primary" disabled={!valid} loading={save.isPending} data-testid="ai-save">{t('ai.assign.save')}</Button>
    </form>
  )
}
