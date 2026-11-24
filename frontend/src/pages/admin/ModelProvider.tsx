import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel, Select } from '../../components/ui'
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
      className="max-w-lg space-y-4"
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
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={removeKey} onChange={(e) => setRemoveKey(e.target.checked)} data-testid="llm-remove-key" />
          Remove stored key
        </label>
      )}
      <ErrorNote error={save.error ?? reset.error} />
      {save.isSuccess && <p role="status" className="text-sm text-emerald-700">Saved.</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="llm-save">Save provider</Button>
        {own && (
          <Button type="button" disabled={reset.isPending} data-testid="llm-reset"
            onClick={() => { if (window.confirm('Go back to the platform default model provider? The stored settings and key are deleted.')) reset.mutate() }}>
            Use platform default
          </Button>
        )}
      </div>
    </form>
  )
}

export default function ModelProvider() {
  const config = useQuery({ queryKey: ['org-llm'], queryFn: api.llmConfig })
  if (config.error) return <ErrorNote error={config.error} />
  if (!config.data) return <p className="text-sm text-slate-500">Loading…</p>
  const c = config.data
  return (
    <Panel title="Model provider">
      <div className="mb-4 space-y-2 text-sm text-slate-600">
        <p data-testid="llm-in-use">
          In use: {c.configured
            ? <><Badge tone="indigo">Your organization's</Badge> {c.provider} · {c.model}</>
            : <><Badge>Platform default</Badge> {c.provider}</>}
        </p>
        {c.configured && <p className="text-xs text-slate-400">Updated {when(c.updated_at)}</p>}
        <p className="text-amber-800">Mandates and deliberation text are sent to this endpoint. Use a provider your data-processing agreement covers.</p>
      </div>
      <ProviderForm config={c} />
    </Panel>
  )
}
