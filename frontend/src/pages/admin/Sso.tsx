import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, Copy } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, ConfirmButton, ErrorNote, Field, Input, Notice, Section, TABLE, TBODY, TD, TH, THEAD } from '../../components/ui'
import { when } from '../../lib/format'
import type { NewScimToken } from '../../types'

export function CopyButton({ value }: { value: string }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  return (
    <Button size="sm" type="button" onClick={() => navigator.clipboard?.writeText(value).then(() => setCopied(true))}>
      {copied ? <Check aria-hidden className="h-4 w-4" strokeWidth={2} /> : <Copy aria-hidden className="h-4 w-4" strokeWidth={1.75} />}
      {copied ? t('admin.copied') : t('admin.copy')}
    </Button>
  )
}

export default function Sso() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const config = useQuery({ queryKey: ['auth-config'], queryFn: api.authConfig })
  const tokens = useQuery({ queryKey: ['scim-tokens'], queryFn: api.scimTokens })
  const [name, setName] = useState('')
  const [created, setCreated] = useState<NewScimToken | null>(null)
  const create = useMutation({
    mutationFn: () => api.createScimToken(name.trim()),
    onSuccess: (tok) => {
      setCreated(tok)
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
      <Section layout="settings" title={t('admin.sso.title')} description={t('admin.sso.lead')}>
        {config.data && (
          <p className="flex flex-wrap items-center gap-2 text-base text-fg">
            {t('admin.sso.onServer')} <Badge tone={config.data.sso ? 'success' : 'neutral'}>{config.data.sso ? t('admin.sso.enabled') : t('admin.sso.notConfigured')}</Badge>
          </p>
        )}
      </Section>
      <Section layout="settings" title={t('admin.sso.scimTitle')} description={t('admin.sso.scimLead')}>
        <div className="mb-6 flex items-center gap-2">
          <code className="flex min-h-8 pointer-coarse:min-h-11 flex-1 items-center truncate rounded-md bg-subtle px-4 font-mono text-sm text-fg" data-testid="scim-url">{scimUrl}</code>
          <CopyButton value={scimUrl} />
        </div>
        {created && (
          <Notice tone="warning" role="status" className="mb-6" data-testid="scim-token-created">
            <p className="font-semibold">{t('admin.sso.copyNow')}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-sm bg-panel px-2 py-1 font-mono text-sm" data-testid="scim-token-value">{created.token}</code>
              <CopyButton value={created.token} />
              <Button size="sm" variant="quiet" onClick={() => setCreated(null)}>{t('admin.done')}</Button>
            </div>
          </Notice>
        )}
        <form className="mb-6 flex max-w-xl items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
          <Field label={t('admin.sso.tokenName')} className="flex-1"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Okta" maxLength={80} /></Field>
          <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>{t('admin.sso.create')}</Button>
        </form>
        <ErrorNote error={create.error ?? revoke.error ?? tokens.error} />
        <div className="overflow-x-auto">
          <table className={TABLE}>
            <thead className={THEAD}>
              <tr><th className={TH}>{t('admin.sso.col.name')}</th><th className={TH}>{t('admin.sso.col.created')}</th><th className={TH}>{t('admin.sso.col.lastUsed')}</th><th className={TH}>{t('admin.sso.col.status')}</th><th className={TH}><span className="sr-only">{t('common.actions')}</span></th></tr>
            </thead>
            <tbody className={TBODY}>
              {tokens.data?.map((tok) => (
                <tr key={tok.id}>
                  <td className={`${TD} font-medium text-fg`}>{tok.name}</td>
                  <td className={`${TD} text-sm text-muted tabular-nums`}>{when(tok.created_at)}</td>
                  <td className={`${TD} text-sm text-muted tabular-nums`}>{tok.last_used_at ? when(tok.last_used_at) : t('admin.never')}</td>
                  <td className={TD}>{tok.revoked_at ? <Badge>{t('admin.sso.revoked')}</Badge> : <Badge tone="success">{t('admin.sso.active')}</Badge>}</td>
                  <td className="py-1 text-right">
                    {!tok.revoked_at && (
                      <ConfirmButton
                        size="sm" variant="danger" disabled={revoke.isPending}
                        title={t('admin.sso.revokeTitle', { name: tok.name })} body={t('admin.sso.revokeBody')} confirmLabel={t('admin.sso.revokeToken')}
                        onConfirm={() => revoke.mutate(tok.id)}
                      >
                        {t('admin.sso.revoke')}
                      </ConfirmButton>
                    )}
                  </td>
                </tr>
              ))}
              {tokens.data?.length === 0 && <tr><td colSpan={5} className="py-4 text-base text-muted">{t('admin.sso.noTokens')}</td></tr>}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  )
}