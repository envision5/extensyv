import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel } from '../../components/ui'
import { when } from '../../lib/format'
import type { NewScimToken } from '../../types'

export function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <Button size="sm" type="button" onClick={() => navigator.clipboard?.writeText(value).then(() => setCopied(true))}>
      {copied ? 'Copied' : 'Copy'}
    </Button>
  )
}

export default function Sso() {
  const qc = useQueryClient()
  const config = useQuery({ queryKey: ['auth-config'], queryFn: api.authConfig })
  const tokens = useQuery({ queryKey: ['scim-tokens'], queryFn: api.scimTokens })
  const [name, setName] = useState('')
  const [created, setCreated] = useState<NewScimToken | null>(null)
  const create = useMutation({
    mutationFn: () => api.createScimToken(name.trim()),
    onSuccess: (t) => {
      setCreated(t)
      setName('')
      qc.invalidateQueries({ queryKey: ['scim-tokens'] })
    },
  })
  const revoke = useMutation({
    mutationFn: api.revokeScimToken,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['scim-tokens'] }),
  })
  const scimUrl = location.origin + (created?.scim_base_url ?? '/scim/v2')
  return (
    <div className="space-y-4">
      <Panel title="Single sign-on">
        {config.data && (
          <p className="text-sm text-slate-600">
            SSO is <Badge tone={config.data.sso ? 'green' : 'slate'}>{config.data.sso ? 'enabled' : 'not configured'}</Badge> on this server.
            The identity provider is configured by the operator (OIDC settings in the backend environment).
          </p>
        )}
      </Panel>

      <Panel title="SCIM provisioning">
        <p className="mb-3 text-sm text-slate-500">Point your identity provider's SCIM 2.0 connector at this URL, with a bearer token from below.</p>
        <div className="mb-4 flex items-center gap-2">
          <code className="flex-1 truncate rounded-lg bg-slate-100 px-3 py-2 text-sm" data-testid="scim-url">{scimUrl}</code>
          <CopyButton value={scimUrl} />
        </div>

        {created && (
          <div className="mb-4 space-y-2 rounded-lg bg-amber-50 p-3 ring-1 ring-amber-200" role="status" data-testid="scim-token-created">
            <p className="text-sm font-medium text-amber-900">Copy this token now. It will not be shown again.</p>
            <div className="flex items-center gap-2">
              <code className="flex-1 truncate rounded bg-white px-2 py-1 text-sm ring-1 ring-amber-200" data-testid="scim-token-value">{created.token}</code>
              <CopyButton value={created.token} />
              <Button size="sm" variant="ghost" onClick={() => setCreated(null)}>Done</Button>
            </div>
          </div>
        )}

        <form className="mb-4 flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
          <div className="flex-1"><Field label="New token name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Okta" maxLength={80} /></Field></div>
          <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>Create token</Button>
        </form>
        <ErrorNote error={create.error ?? revoke.error ?? tokens.error} />

        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr><th className="pb-2 font-medium">Name</th><th className="pb-2 font-medium">Created</th><th className="pb-2 font-medium">Last used</th><th className="pb-2 font-medium">Status</th><th /></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {tokens.data?.map((t) => (
              <tr key={t.id}>
                <td className="py-2 pr-3 font-medium text-slate-800">{t.name}</td>
                <td className="py-2 pr-3 text-xs text-slate-500">{when(t.created_at)}</td>
                <td className="py-2 pr-3 text-xs text-slate-500">{t.last_used_at ? when(t.last_used_at) : 'never'}</td>
                <td className="py-2 pr-3">{t.revoked_at ? <Badge>revoked</Badge> : <Badge tone="green">active</Badge>}</td>
                <td className="py-2 text-right">
                  {!t.revoked_at && (
                    <Button size="sm" variant="danger" disabled={revoke.isPending}
                      onClick={() => { if (window.confirm(`Revoke "${t.name}"? Provisioning with it stops immediately.`)) revoke.mutate(t.id) }}>
                      Revoke
                    </Button>
                  )}
                </td>
              </tr>
            ))}
            {tokens.data?.length === 0 && <tr><td colSpan={5} className="py-3 text-sm text-slate-400">No tokens yet.</td></tr>}
          </tbody>
        </table>
      </Panel>
    </div>
  )
}
