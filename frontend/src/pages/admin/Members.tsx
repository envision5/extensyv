import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import { api, useMe } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Loading, Notice, Section, Select, TABLE, TBODY, TD, TH, THEAD } from '../../components/ui'
import { ROLE_TONE, type Tone, when } from '../../lib/format'
import type { Member, OrgRole } from '../../types'

const STATUS_TONE: Record<Member['status'], Tone> = { invited: 'warning', active: 'success', deactivated: 'neutral' }

export const parseRoles = (s: string) => [...new Set(s.split(',').map((r) => r.trim().toLowerCase()).filter(Boolean))]

function rolesFor(myRole: OrgRole): OrgRole[] {
  return myRole === 'owner' ? ['member', 'auditor', 'admin', 'owner'] : ['member', 'auditor', 'admin']
}

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    qc.invalidateQueries({ queryKey: ['members'] })
    qc.invalidateQueries({ queryKey: ['users'] })
  }
}

function InviteForm({ myRole }: { myRole: OrgRole }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState<OrgRole>('member')
  const [functional, setFunctional] = useState('')
  const invite = useMutation({
    mutationFn: () => api.inviteMember({ email: email.trim(), name: name.trim(), role, functional_roles: parseRoles(functional) }),
    onSuccess: () => {
      refresh()
      setEmail(''); setName(''); setRole('member'); setFunctional('')
    },
  })
  return (
    <Section layout="settings" title={t('admin.members.inviteTitle')} description={t('admin.members.inviteLead')}>
      <form className="max-w-2xl space-y-6" onSubmit={(e) => { e.preventDefault(); if (email.trim()) invite.mutate() }}>
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label={t('admin.members.workEmail')}><Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t('admin.members.emailPlaceholder')} data-testid="invite-email" /></Field>
          <Field label={t('admin.members.name')} hint={t('admin.members.nameHint')}><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label={t('admin.members.role')}>
            <Select value={role} onChange={(e) => setRole(e.target.value as OrgRole)} data-testid="invite-role">
              {rolesFor(myRole).map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.members.functional')} hint={t('admin.members.functionalHint')}><Input value={functional} onChange={(e) => setFunctional(e.target.value)} /></Field>
        </div>
        <ErrorNote error={invite.error} />
        {invite.data && <Notice tone="success" role="status">{t('admin.members.invited', { email: invite.data.email })}</Notice>}
        <Button type="submit" variant="primary" disabled={!email.trim() || invite.isPending} data-testid="invite-submit">{t('admin.members.send')}</Button>
      </form>
    </Section>
  )
}

function MemberRow({ m, myId, myRole }: { m: Member; myId: string; myRole: OrgRole }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [functional, setFunctional] = useState(m.functional_roles.join(', '))
  const [erasing, setErasing] = useState(false)
  const [confirm, setConfirm] = useState('')
  const done = { onSuccess: refresh }
  const update = useMutation({ mutationFn: (b: { role?: OrgRole; functional_roles?: string[] }) => api.updateMember(m.user_id, b), ...done })
  const deactivate = useMutation({ mutationFn: () => api.deactivateMember(m.user_id), ...done })
  const reactivate = useMutation({ mutationFn: () => api.reactivateMember(m.user_id), ...done })
  const erase = useMutation({ mutationFn: () => api.eraseMember(m.user_id), ...done })
  const self = m.user_id === myId
  const canEditRole = myRole === 'owner' || m.role !== 'owner'
  const confirmText = m.email ?? m.name
  const functionalChanged = parseRoles(functional).join(',') !== m.functional_roles.join(',')
  const busy = update.isPending || deactivate.isPending || reactivate.isPending || erase.isPending
  const error = update.error ?? deactivate.error ?? reactivate.error ?? erase.error
  return (
    <>
      <tr className="align-top" data-testid={`member-${m.email ?? m.user_id}`}>
        <td className={TD}>
          <div className="font-medium text-fg">{m.name || '—'}{self && <span className="ml-2 text-sm text-muted">{t('common.you')}</span>}</div>
          <div className="text-sm text-muted">{m.email ?? '—'}{m.title && ` · ${m.title}`}</div>
        </td>
        <td className={TD}>
          {canEditRole ? (
            <Select aria-label={t('admin.members.roleOf', { name: m.name })} className="!w-32" value={m.role} disabled={busy}
              onChange={(e) => update.mutate({ role: e.target.value as OrgRole })}>
              {rolesFor(myRole).map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
            </Select>
          ) : <Badge tone={ROLE_TONE[m.role]}>{t(`role.${m.role}`)}</Badge>}
        </td>
        <td className={TD}>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); update.mutate({ functional_roles: parseRoles(functional) }) }}>
            <Input aria-label={t('admin.members.functionalOf', { name: m.name })} className="!w-40" value={functional} onChange={(e) => setFunctional(e.target.value)} placeholder={t('admin.members.none')} />
            {functionalChanged && <Button size="sm" type="submit" disabled={busy}>{t('common.save')}</Button>}
          </form>
        </td>
        <td className={TD}>
          <Badge tone={STATUS_TONE[m.status]}>{t(`admin.members.status.${m.status}`)}</Badge>
          <div className="mt-1 text-sm text-muted">{t(`admin.members.source.${m.source}`, { defaultValue: m.source })}</div>
        </td>
        <td className={`${TD} text-sm text-muted tabular-nums`}>{m.last_login_at ? when(m.last_login_at) : t('admin.never')}</td>
        <td className="py-2 text-right whitespace-nowrap">
          {!self && m.status !== 'deactivated' && <Button size="sm" disabled={busy} onClick={() => deactivate.mutate()}>{t('admin.members.deactivate')}</Button>}
          {!self && m.status === 'deactivated' && <Button size="sm" disabled={busy} onClick={() => reactivate.mutate()}>{t('admin.members.reactivate')}</Button>}
          {!self && myRole === 'owner' && <Button size="sm" variant="quiet" className="ml-1 !text-danger" disabled={busy} aria-expanded={erasing} onClick={() => setErasing(!erasing)}>{t('admin.members.erase')}</Button>}
        </td>
      </tr>
      {(erasing || error) && (
        <tr>
          <td colSpan={6} className="pb-4">
            <ErrorNote error={error} />
            {erasing && (
              <form className="mt-2 space-y-4 rounded-md bg-danger-subtle p-4"
                onSubmit={(e) => { e.preventDefault(); if (confirm === confirmText) erase.mutate() }}>
                <p className="text-base text-fg">
                  {t('admin.members.eraseBody', { name: m.name || t('admin.members.thisPerson') })}{' '}
                  <Trans i18nKey="admin.members.eraseConfirm" values={{ text: confirmText }} components={{ b: <strong /> }} />
                </p>
                <div className="flex flex-wrap gap-2">
                  <Input aria-label={t('admin.members.eraseConfirmLabel')} className="!w-72" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
                  <Button size="sm" type="submit" variant="danger" disabled={confirm !== confirmText || busy}>{t('admin.members.erasePermanently')}</Button>
                  <Button size="sm" type="button" variant="quiet" onClick={() => { setErasing(false); setConfirm('') }}>{t('common.cancel')}</Button>
                </div>
              </form>
            )}
          </td>
        </tr>
      )}
    </>
  )
}

export default function Members() {
  const { t } = useTranslation()
  const me = useMe().data!
  const members = useQuery({ queryKey: ['members'], queryFn: api.members })
  return (
    <div className="space-y-12">
      <Section title={t('admin.members.title')} description={t('admin.members.lead')}>
        <ErrorNote error={members.error} />
        {members.isPending && <Loading />}
        {members.data && (
          <div className="overflow-x-auto">
            <table className={TABLE}>
              <thead className={THEAD}>
                <tr><th className={TH}>{t('admin.members.col.person')}</th><th className={TH}>{t('admin.members.col.role')}</th><th className={TH}>{t('admin.members.col.functional')}</th><th className={TH}>{t('admin.members.col.status')}</th><th className={TH}>{t('admin.members.col.lastLogin')}</th><th className={TH}><span className="sr-only">{t('common.actions')}</span></th></tr>
              </thead>
              <tbody className={TBODY}>
                {members.data.map((m) => <MemberRow key={m.user_id} m={m} myId={me.user.id} myRole={me.membership.role} />)}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      <InviteForm myRole={me.membership.role} />
    </div>
  )
}
