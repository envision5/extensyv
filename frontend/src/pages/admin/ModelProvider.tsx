import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ConfirmButton, ErrorNote, Field, Input, Loading, Notice, Section, Select } from '../../components/ui'
import { when } from '../../lib/format'
import type { LlmConfig, LlmConfigInput, LlmProvider } from '../../types'

const PROVIDERS: { value: LlmProvider; label: string }[] = [
  { value: 'openai', label: 'OpenAI-compatible API' },
  { value: 'ollama', label: 'Ollama' },
]

function ProviderForm({ config }: { config: LlmConfig }) {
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
      <Field label="Provider">
        <Select value={provider} onChange={(e) => setProvider(e.target.value as LlmProvider)} data-testid="llm-provider">
          {PROVIDERS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </Select>
      </Field>
      <Field label="Base URL" hint="Must be https and reachable on the public internet.">
        <Input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.openai.com/v1" maxLength={500} data-testid="llm-base-url" />
      </Field>
      <Field label="Model">
        <Input value={model} onChange={(e) => setModel(e.target.value)} placeholder="gpt-4o-mini" maxLength={200} data-testid="llm-model" />
      </Field>
      <Field label="API key">
        <Input
          type="password" autoComplete="off" value={apiKey} disabled={removeKey} maxLength={500} data-testid="llm-api-key"
          onChange={(e) => setApiKey(e.target.value)}
          placeholder={own?.has_api_key ? '•••••• stored — leave blank to keep' : 'Optional'}
        />
      </Field>
      {own?.has_api_key && (
        <Checkbox checked={removeKey} onChange={(e) => setRemoveKey(e.target.checked)} data-testid="llm-remove-key" label="Remove stored key" />
      )}
      <ErrorNote error={save.error ?? reset.error} />
      {save.isSuccess && <Notice tone="success" role="status">Saved.</Notice>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="llm-save">Save provider</Button>
        {own && (
          <ConfirmButton
            disabled={reset.isPending} data-testid="llm-reset" variant="danger"
            title="Go back to the platform default?" body="The stored provider settings and API key are deleted."
            confirmLabel="Use platform default" onConfirm={() => reset.mutate()}
          >
            Use platform default
          </ConfirmButton>
        )}
      </div>
    </form>
  )
}

export default function ModelProvider() {
  const config = useQuery({ queryKey: ['org-llm'], queryFn: api.llmConfig })
  if (config.error) return <ErrorNote error={config.error} />
  if (!config.data) return <Loading />
  const c = config.data
  return (
    <Section layout="settings" title="Model provider" description="The model endpoint your organization's agents use.">
      <div className="mb-8 max-w-lg space-y-4 text-base text-fg">
        <p data-testid="llm-in-use">
          In use: {c.configured
            ? <><Badge tone="info">Your organization's</Badge> <span className="ml-2">{c.provider} · <span className="font-mono text-sm">{c.model}</span></span></>
            : <><Badge>Platform default</Badge> <span className="ml-2">{c.provider}</span></>}
        </p>
        {c.configured && <p className="text-sm text-muted">Updated {when(c.updated_at)}</p>}
        <Notice tone="warning">Mandates and deliberation text are sent to this endpoint. Use a provider your data-processing agreement covers.</Notice>
      </div>
      <ProviderForm config={c} />
    </Section>
  )
}
