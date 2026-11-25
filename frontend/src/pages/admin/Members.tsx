import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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
    <Section layout="settings" title="Invite someone" description="They join on their first sign-in, with the role you choose here.">
      <form className="max-w-2xl space-y-6" onSubmit={(e) => { e.preventDefault(); if (email.trim()) invite.mutate() }}>
        <div className="grid gap-6 sm:grid-cols-2">
          <Field label="Work email"><Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="jane@company.com" data-testid="invite-email" /></Field>
          <Field label="Name" hint="Optional; replaced by the identity provider's name at first sign-in."><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Role">
            <Select value={role} onChange={(e) => setRole(e.target.value as OrgRole)} data-testid="invite-role">
              {rolesFor(myRole).map((r) => <option key={r} value={r}>{r}</option>)}
            </Select>
          </Field>
          <Field label="Functional roles" hint="Comma-separated, e.g. legal, finance."><Input value={functional} onChange={(e) => setFunctional(e.target.value)} /></Field>
        </div>
        <ErrorNote error={invite.error} />
        {invite.data && <Notice tone="success" role="status">Invited {invite.data.email}. They join on their first sign-in.</Notice>}
        <Button type="submit" variant="primary" disabled={!email.trim() || invite.isPending} data-testid="invite-submit">Send invitation</Button>
      </form>
    </Section>
  )
}

function MemberRow({ m, myId, myRole }: { m: Member; myId: string; myRole: OrgRole }) {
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
          <div className="font-medium text-fg">{m.name || '—'}{self && <span className="ml-2 text-sm text-muted">(you)</span>}</div>
          <div className="text-sm text-muted">{m.email ?? '—'}{m.title && ` · ${m.title}`}</div>
        </td>
        <td className={TD}>
          {canEditRole ? (
            <Select aria-label={`Role of ${m.name}`} className="!w-32" value={m.role} disabled={busy}
              onChange={(e) => update.mutate({ role: e.target.value as OrgRole })}>
              {rolesFor(myRole).map((r) => <option key={r} value={r}>{r}</option>)}
            </Select>
          ) : <Badge tone={ROLE_TONE[m.role]}>{m.role}</Badge>}
        </td>
        <td className={TD}>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); update.mutate({ functional_roles: parseRoles(functional) }) }}>
            <Input aria-label={`Functional roles of ${m.name}`} className="!w-40" value={functional} onChange={(e) => setFunctional(e.target.value)} placeholder="none" />
            {functionalChanged && <Button size="sm" type="submit" disabled={busy}>Save</Button>}
          </form>
        </td>
        <td className={TD}>
          <Badge tone={STATUS_TONE[m.status]}>{m.status}</Badge>
          <div className="mt-1 text-sm text-muted">{m.source}</div>
        </td>
        <td className={`${TD} text-sm text-muted tabular-nums`}>{m.last_login_at ? when(m.last_login_at) : 'never'}</td>
        <td className="py-2 text-right whitespace-nowrap">
          {!self && m.status !== 'deactivated' && <Button size="sm" disabled={busy} onClick={() => deactivate.mutate()}>Deactivate</Button>}
          {!self && m.status === 'deactivated' && <Button size="sm" disabled={busy} onClick={() => reactivate.mutate()}>Reactivate</Button>}
          {!self && myRole === 'owner' && <Button size="sm" variant="quiet" className="ml-1 !text-danger" disabled={busy} aria-expanded={erasing} onClick={() => setErasing(!erasing)}>Erase…</Button>}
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
                  Erasing removes {m.name || 'this person'}'s personal data and cannot be undone. Decision records keep only a pseudonymous id.
                  Type <strong>{confirmText}</strong> to confirm.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Input aria-label="Confirm erase" className="!w-72" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
                  <Button size="sm" type="submit" variant="danger" disabled={confirm !== confirmText || busy}>Erase permanently</Button>
                  <Button size="sm" type="button" variant="quiet" onClick={() => { setErasing(false); setConfirm('') }}>Cancel</Button>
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
  const me = useMe().data!
  const members = useQuery({ queryKey: ['members'], queryFn: api.members })
  return (
    <div className="space-y-12">
      <Section title="Members" description="Everyone with access to this organization. Changes apply at their next request.">
        <ErrorNote error={members.error} />
        {members.isPending && <Loading />}
        {members.data && (
          <div className="overflow-x-auto">
            <table className={TABLE}>
              <thead className={THEAD}>
                <tr><th className={TH}>Person</th><th className={TH}>Role</th><th className={TH}>Functional roles</th><th className={TH}>Status</th><th className={TH}>Last sign-in</th><th className={TH}><span className="sr-only">Actions</span></th></tr>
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
