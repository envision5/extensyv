import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ConfirmButton, ErrorNote, Field, Input, Loading, Notice, Section, Select } from '../../components/ui'
import { when } from '../../lib/format'
import type { LlmConfig, LlmConfigInput, LlmProvider } from '../../types'

const PROVIDERS: LlmProvider[] = ['openai', 'ollama']

function ProviderForm({ config }: { config: LlmConfig }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const own = config.configured ? config : null
  const [provider, setProvider] = useState<LlmProvider>(own?.provider ?? 'openai')
  const [baseUrl, setBaseUrl] = useState(own?.base_url ?? '')
  const [model, setModel] = useState(own?.model ?? '')
  const [apiKey, setApiKey] = useState('')
  const [removeKey, setRemoveKey] = useState(false)
  const done = (c: LlmConfig) => {
    qc.setQueryData(['org-llm'], c)
    setApiKey('')
    setRemoveKey(false)
  }
  const save = useMutation({ mutationFn: (b: LlmConfigInput) => api.saveLlmConfig(b), onSuccess: done })
  const reset = useMutation({
    mutationFn: api.resetLlmConfig,
    onSuccess: (c: LlmConfig) => {
      done(c)
      save.reset()
      setProvider('openai')
      setBaseUrl('')
      setModel('')
    },
  })
  const valid = !!baseUrl.trim() && !!model.trim()
  return (
    <form
      className="max-w-lg space-y-6"
      onSubmit={(e) => {
        e.preventDefault()
        if (!valid) return
        const body: LlmConfigInput = { provider, base_url: baseUrl.trim(), model: model.trim() }
        // Omitted keeps the stored key; "" removes it; a value replaces it.
        if (removeKey) body.api_key = ''
        else if (apiKey) body.api_key = apiKey
        save.mutate(body)
      }}
    >
      <Field label={t('admin.llm.provider')}>
        <Select value={provider} onChange={(e) => setProvider(e.target.value as LlmProvider)} data-testid="llm-provider">
          {PROVIDERS.map((v) => <option key={v} value={v} translate={v === 'ollama' ? 'no' : undefined}>{v === 'ollama' ? 'Ollama' : t('admin.llm.openai')}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.llm.baseUrl')} hint={t('admin.llm.baseUrlHint')}>
        <Input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.openai.com/v1" maxLength={500} data-testid="llm-base-url" />
      </Field>
      <Field label={t('admin.llm.model')}>
        <Input value={model} onChange={(e) => setModel(e.target.value)} placeholder="gpt-4o-mini" maxLength={200} data-testid="llm-model" />
      </Field>
      <Field label={t('admin.llm.apiKey')}>
        <Input
          type="password" autoComplete="off" value={apiKey} disabled={removeKey} maxLength={500} data-testid="llm-api-key"
          onChange={(e) => setApiKey(e.target.value)}
          placeholder={own?.has_api_key ? t('admin.llm.keyStored') : t('admin.llm.optional')}
        />
      </Field>
      {own?.has_api_key && (
        <Checkbox checked={removeKey} onChange={(e) => setRemoveKey(e.target.checked)} data-testid="llm-remove-key" label={t('admin.llm.removeKey')} />
      )}
      <ErrorNote error={save.error ?? reset.error} />
      {save.isSuccess && <Notice tone="success" role="status">{t('admin.saved')}</Notice>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="llm-save">{t('admin.llm.save')}</Button>
        {own && (
          <ConfirmButton
            disabled={reset.isPending} data-testid="llm-reset" variant="danger"
            title={t('admin.llm.resetTitle')} body={t('admin.llm.resetBody')}
            confirmLabel={t('admin.llm.useDefault')} onConfirm={() => reset.mutate()}
          >
            {t('admin.llm.useDefault')}
          </ConfirmButton>
        )}
      </div>
    </form>
  )
}

export default function ModelProvider() {
  const { t } = useTranslation()
  const config = useQuery({ queryKey: ['org-llm'], queryFn: api.llmConfig })
  if (config.error) return <ErrorNote error={config.error} />
  if (!config.data) return <Loading />
  const c = config.data
  return (
    <Section layout="settings" title={t('admin.llm.title')} description={t('admin.llm.lead')}>
      <div className="mb-8 max-w-lg space-y-4 text-base text-fg">
        <p data-testid="llm-in-use">
          {t('admin.llm.inUse')} {c.configured
            ? <><Badge tone="info">{t('admin.llm.yours')}</Badge> <span className="ml-2">{c.provider} · <span className="font-mono text-sm">{c.model}</span></span></>
            : <><Badge>{t('admin.llm.platform')}</Badge> <span className="ml-2">{c.provider}</span></>}
        </p>
        {c.configured && <p className="text-sm text-muted">{t('admin.llm.updated', { when: when(c.updated_at) })}</p>}
        <Notice tone="warning">{t('admin.llm.dpa')}</Notice>
      </div>
      <ProviderForm config={c} />
    </Section>
  )
}
