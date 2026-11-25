import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, ConfirmButton, ErrorNote, Field, Input, Notice, Section, TABLE, TBODY, TD, TH, THEAD } from '../../components/ui'
import { when } from '../../lib/format'
import type { NewScimToken } from '../../types'

export function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <Button size="sm" type="button" onClick={() => navigator.clipboard?.writeText(value).then(() => setCopied(true))}>
      {copied ? <Check aria-hidden className="h-4 w-4" strokeWidth={2} /> : <Copy aria-hidden className="h-4 w-4" strokeWidth={1.75} />}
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
    <div className="space-y-12">
      <Section layout="settings" title="Single sign-on" description="The identity provider is configured by the operator (OIDC settings in the backend environment).">
        {config.data && (
          <p className="flex flex-wrap items-center gap-2 text-base text-fg">
            SSO on this server: <Badge tone={config.data.sso ? 'success' : 'neutral'}>{config.data.sso ? 'enabled' : 'not configured'}</Badge>
          </p>
        )}
      </Section>
      <Section layout="settings" title="SCIM provisioning" description="Point your identity provider's SCIM 2.0 connector at this URL, with a bearer token from below.">
        <div className="mb-6 flex items-center gap-2">
          <code className="flex min-h-8 pointer-coarse:min-h-11 flex-1 items-center truncate rounded-md bg-subtle px-4 font-mono text-sm text-fg" data-testid="scim-url">{scimUrl}</code>
          <CopyButton value={scimUrl} />
        </div>
        {created && (
          <Notice tone="warning" role="status" className="mb-6" data-testid="scim-token-created">
            <p className="font-semibold">Copy this token now. It will not be shown again.</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-sm bg-panel px-2 py-1 font-mono text-sm" data-testid="scim-token-value">{created.token}</code>
              <CopyButton value={created.token} />
              <Button size="sm" variant="quiet" onClick={() => setCreated(null)}>Done</Button>
            </div>
          </Notice>
        )}
        <form className="mb-6 flex max-w-xl items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
          <Field label="New token name" className="flex-1"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Okta" maxLength={80} /></Field>
          <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>Create token</Button>
        </form>
        <ErrorNote error={create.error ?? revoke.error ?? tokens.error} />
        <div className="overflow-x-auto">
          <table className={TABLE}>
            <thead className={THEAD}>
              <tr><th className={TH}>Name</th><th className={TH}>Created</th><th className={TH}>Last used</th><th className={TH}>Status</th><th className={TH}><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody className={TBODY}>
              {tokens.data?.map((t) => (
                <tr key={t.id}>
                  <td className={`${TD} font-medium text-fg`}>{t.name}</td>
                  <td className={`${TD} text-sm text-muted tabular-nums`}>{when(t.created_at)}</td>
                  <td className={`${TD} text-sm text-muted tabular-nums`}>{t.last_used_at ? when(t.last_used_at) : 'never'}</td>
                  <td className={TD}>{t.revoked_at ? <Badge>revoked</Badge> : <Badge tone="success">active</Badge>}</td>
                  <td className="py-1 text-right">
                    {!t.revoked_at && (
                      <ConfirmButton
                        size="sm" variant="danger" disabled={revoke.isPending}
                        title={`Revoke “${t.name}”?`} body="Provisioning with it stops immediately." confirmLabel="Revoke token"
                        onConfirm={() => revoke.mutate(t.id)}
                      >
                        Revoke
                      </ConfirmButton>
                    )}
                  </td>
                </tr>
              ))}
              {tokens.data?.length === 0 && <tr><td colSpan={5} className="py-4 text-base text-muted">No tokens yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  )
}