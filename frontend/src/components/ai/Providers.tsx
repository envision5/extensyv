import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ConfirmButton, ErrorNote, Field, Input, Notice, Select, Switch } from '../ui'
import { hostOf, pickRows, toAdd, type PickRow } from '../../lib/ai'
import type { DiscoveredModel, ModelKind, ProviderRow } from '../../types'

export const PROVIDERS_KEY = ['ai-providers']
export const CATALOG_KEY = ['ai-catalog']

function useRefreshCatalog() {
  const qc = useQueryClient()
  return () => { qc.invalidateQueries({ queryKey: PROVIDERS_KEY }); qc.invalidateQueries({ queryKey: CATALOG_KEY }); qc.invalidateQueries({ queryKey: ['org-ai'] }) }
}

/** What a provider reported. The administrator picks what to offer, says what each is for, and which text models members may choose. */
function Discovery({ provider, found, onDone }: { provider: ProviderRow; found: DiscoveredModel[]; onDone: () => void }) {
  const { t } = useTranslation()
  const refresh = useRefreshCatalog()
  const [rows, setRows] = useState<PickRow[]>(() => pickRows(found))
  const [filter, setFilter] = useState('')
  const [showOther, setShowOther] = useState(false)
  const add = useMutation({ mutationFn: () => api.addModels(provider.id, toAdd(rows)), onSuccess: () => { refresh(); onDone() } })
  const set = (id: string, patch: Partial<PickRow>) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  const shown = rows.filter((r) => r.id.toLowerCase().includes(filter.trim().toLowerCase()) && (showOther || r.guess !== 'other' || r.picked))
  const count = toAdd(rows).length
  const hidden = rows.filter((r) => r.guess === 'other').length
  return (
    <div className="space-y-3 rounded-md border border-border p-3" data-testid={`discovery-${provider.id}`}>
      <p className="text-sm text-muted">{t('ai.providers.found', { count: found.length, name: provider.name })}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t('ai.providers.filter')} aria-label={t('ai.providers.filter')} className="max-w-60" data-testid="discovery-filter" />
        {hidden > 0 && <Checkbox checked={showOther} onChange={(e) => setShowOther(e.target.checked)} label={t('ai.providers.showOther', { count: hidden })} data-testid="discovery-other" />}
      </div>
      {shown.length === 0 ? <p className="text-sm text-muted">{t('ai.providers.nothing')}</p> : (
        <ul className="max-h-80 divide-y divide-border overflow-auto rounded-md border border-border" data-testid="discovery-list">
          {shown.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-3 px-3 py-1.5" data-testid={`found-${r.id}`}>
              <Checkbox checked={r.picked} onChange={(e) => set(r.id, { picked: e.target.checked })} className="min-w-0 flex-1"
                label={<span className="font-mono text-sm">{r.id}</span>} data-testid={`pick-${r.id}`} />
              {r.added.length > 0 && <Badge dot={false}>{t('ai.providers.alreadyAdded')}</Badge>}
              <Select value={r.kind} onChange={(e) => set(r.id, { kind: e.target.value as ModelKind })} aria-label={t('ai.providers.kindFor', { name: r.id })} className="w-44" data-testid={`kind-${r.id}`}>
                {(['text', 'stt', 'tts'] as const).map((k) => <option key={k} value={k}>{t(`ai.kind.${k}`)}</option>)}
              </Select>
              {r.kind === 'text' && <Checkbox checked={r.offer} onChange={(e) => set(r.id, { offer: e.target.checked })} label={t('ai.providers.offer')} data-testid={`offer-${r.id}`} />}
            </li>
          ))}
        </ul>
      )}
      <ErrorNote error={add.error} />
      <div className="flex gap-2">
        <Button variant="primary" size="sm" disabled={count === 0} loading={add.isPending} onClick={() => add.mutate()} data-testid="discovery-add">{t('ai.providers.addN', { count })}</Button>
        <Button size="sm" variant="ghost" onClick={onDone}>{t('common.cancel')}</Button>
      </div>
    </div>
  )
}

function ProviderItem({ p, auto }: { p: ProviderRow; auto: boolean }) {
  const { t } = useTranslation()
  const refresh = useRefreshCatalog()
  const [found, setFound] = useState<DiscoveredModel[] | null>(null)
  const find = useMutation({ mutationFn: () => api.discoverModels(p.id), onSuccess: setFound })
  const toggle = useMutation({ mutationFn: (enabled: boolean) => api.patchProvider(p.id, { enabled }), onSuccess: refresh })
  const remove = useMutation({ mutationFn: () => api.deleteProvider(p.id), onSuccess: refresh })
  useEffect(() => { if (auto) find.mutate() }, [])  // a provider just added is asked for its models straight away
  return (
    <li className="space-y-3 px-4 py-3" data-testid={`provider-${p.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-base font-medium text-fg">{p.name}</span>
        <Badge dot={false}>{p.kind === 'ollama' ? 'Ollama' : t('ai.providers.openai')}</Badge>
        {p.base_url && <span className="font-mono text-sm text-muted">{hostOf(p.base_url)}</span>}
        {p.has_api_key && <Badge dot={false}>{t('ai.providers.keyStored')}</Badge>}
        {!p.enabled && p.editable && <Badge tone="warning">{t('ai.providers.off')}</Badge>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" loading={find.isPending} disabled={!p.enabled} onClick={() => find.mutate()} data-testid={`find-${p.id}`}>{t('ai.providers.find')}</Button>
        {p.editable ? (
          <>
            <Switch checked={p.enabled} onCheckedChange={(v) => toggle.mutate(v)} label={t('ai.providers.on')} />
            <ConfirmButton size="sm" variant="ghost" title={t('ai.providers.removeTitle', { name: p.name })} body={t('ai.providers.removeBody')} confirmLabel={t('ai.providers.remove')}
              onConfirm={() => remove.mutate()} data-testid={`remove-${p.id}`}>{t('ai.providers.remove')}</ConfirmButton>
          </>
        ) : (
          <Link to="/admin/llm" className="text-sm underline">{t('ai.providers.editDefault')}</Link>
        )}
      </div>
      <ErrorNote error={find.error ?? toggle.error ?? remove.error} />
      {found && <Discovery provider={p} found={found} onDone={() => setFound(null)} />}
    </li>
  )
}

function AddProvider({ onAdded }: { onAdded: (p: ProviderRow) => void }) {
  const { t } = useTranslation()
  const refresh = useRefreshCatalog()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'openai' | 'ollama'>('openai')
  const [url, setUrl] = useState('')
  const [key, setKey] = useState('')
  const valid = name.trim() !== '' && /^https:\/\/[^\s/]+/i.test(url.trim())
  const add = useMutation({
    mutationFn: () => api.addProvider({ name: name.trim(), kind, base_url: url.trim(), ...(key ? { api_key: key } : {}) }),
    onSuccess: (p) => { refresh(); setOpen(false); setName(''); setUrl(''); setKey(''); onAdded(p) },
  })
  if (!open) return <Button onClick={() => setOpen(true)} data-testid="provider-new">{t('ai.providers.add')}</Button>
  return (
    <form className="max-w-xl space-y-3 rounded-md border border-border p-4" data-testid="provider-form" onSubmit={(e) => { e.preventDefault(); if (valid) add.mutate() }}>
      <Field label={t('ai.providers.name')}><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder={t('ai.providers.namePlaceholder')} data-testid="provider-name" /></Field>
      <Field label={t('ai.providers.type')}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as 'openai' | 'ollama')} data-testid="provider-kind">
          <option value="openai">{t('ai.providers.openai')}</option>
          <option value="ollama">Ollama</option>
        </Select>
      </Field>
      <Field label={t('ai.providers.url')} hint={t('ai.providers.urlHint')}>
        <Input value={url} onChange={(e) => setUrl(e.target.value)} maxLength={500} placeholder={kind === 'ollama' ? 'https://ollama.example.com' : 'https://api.openai.com/v1'} data-testid="provider-url" />
      </Field>
      <Field label={t('ai.providers.key')}>
        <Input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} maxLength={500} placeholder={t('ai.providers.optional')} data-testid="provider-key" />
      </Field>
      <ErrorNote error={add.error} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!valid} loading={add.isPending} data-testid="provider-save">{t('ai.providers.addAndFind')}</Button>
        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
      </div>
    </form>
  )
}

/** The providers the organization uses. Models are not typed in: they are found by asking each provider what it has. */
export function Providers() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: PROVIDERS_KEY, queryFn: api.providers })
  const [autoFind, setAutoFind] = useState<string | null>(null)
  if (q.error) return <ErrorNote error={q.error} />
  return (
    <div className="space-y-4" data-testid="providers">
      <Notice tone="warning">{t('ai.providers.dpa')}</Notice>
      <ul className="divide-y divide-border rounded-md border border-border">
        {(q.data ?? []).map((p) => <ProviderItem key={p.id} p={p} auto={autoFind === p.id} />)}
      </ul>
      <AddProvider onAdded={(p) => setAutoFind(p.id)} />
    </div>
  )
}
