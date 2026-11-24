import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, useMe } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel, Select } from '../../components/ui'
import { ROLE_TONE, type Tone, when } from '../../lib/format'
import type { Member, OrgRole } from '../../types'

const STATUS_TONE: Record<Member['status'], Tone> = { invited: 'sky', active: 'green', deactivated: 'slate' }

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
    <Panel title="Invite someone">
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (email.trim()) invite.mutate() }}>
        <div className="grid gap-3 sm:grid-cols-2">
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
        {invite.data && <p role="status" className="text-sm text-emerald-700">Invited {invite.data.email}. They join on their first sign-in.</p>}
        <Button type="submit" variant="primary" disabled={!email.trim() || invite.isPending} data-testid="invite-submit">Send invitation</Button>
      </form>
    </Panel>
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
        <td className="py-2 pr-3">
          <div className="font-medium text-slate-900">{m.name || '—'}{self && <span className="ml-1 text-xs text-slate-400">(you)</span>}</div>
          <div className="text-xs text-slate-500">{m.email ?? '—'}{m.title && ` · ${m.title}`}</div>
        </td>
        <td className="py-2 pr-3">
          {canEditRole ? (
            <Select aria-label={`Role of ${m.name}`} className="!w-32 !py-1" value={m.role} disabled={busy}
              onChange={(e) => update.mutate({ role: e.target.value as OrgRole })}>
              {rolesFor(myRole).map((r) => <option key={r} value={r}>{r}</option>)}
            </Select>
          ) : <Badge tone={ROLE_TONE[m.role]}>{m.role}</Badge>}
        </td>
        <td className="py-2 pr-3">
          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); update.mutate({ functional_roles: parseRoles(functional) }) }}>
            <Input aria-label={`Functional roles of ${m.name}`} className="!w-36 !py-1" value={functional} onChange={(e) => setFunctional(e.target.value)} placeholder="none" />
            {functionalChanged && <Button size="sm" type="submit" disabled={busy}>Save</Button>}
          </form>
        </td>
        <td className="py-2 pr-3">
          <Badge tone={STATUS_TONE[m.status]}>{m.status}</Badge>
          <div className="mt-1 text-xs text-slate-400">{m.source}</div>
        </td>
        <td className="py-2 pr-3 text-xs text-slate-500">{m.last_login_at ? when(m.last_login_at) : 'never'}</td>
        <td className="py-2 text-right whitespace-nowrap">
          {!self && m.status !== 'deactivated' && <Button size="sm" disabled={busy} onClick={() => deactivate.mutate()}>Deactivate</Button>}
          {!self && m.status === 'deactivated' && <Button size="sm" disabled={busy} onClick={() => reactivate.mutate()}>Reactivate</Button>}
          {!self && myRole === 'owner' && <Button size="sm" variant="ghost" className="ml-1 !text-red-600" disabled={busy} onClick={() => setErasing(!erasing)}>Erase…</Button>}
        </td>
      </tr>
      {(erasing || error) && (
        <tr>
          <td colSpan={6} className="pb-3">
            <ErrorNote error={error} />
            {erasing && (
              <form className="mt-2 space-y-2 rounded-lg bg-red-50 p-3 ring-1 ring-red-200"
                onSubmit={(e) => { e.preventDefault(); if (confirm === confirmText) erase.mutate() }}>
                <p className="text-sm text-red-800">
                  Erasing removes {m.name || 'this person'}'s personal data and cannot be undone. Decision records keep only a pseudonymous id.
                  Type <strong>{confirmText}</strong> to confirm.
                </p>
                <div className="flex gap-2">
                  <Input aria-label="Confirm erase" className="!w-72 !py-1" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
                  <Button size="sm" type="submit" variant="danger" disabled={confirm !== confirmText || busy}>Erase permanently</Button>
                  <Button size="sm" type="button" variant="ghost" onClick={() => { setErasing(false); setConfirm('') }}>Cancel</Button>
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
    <div className="space-y-4">
      <Panel title="Members">
        <ErrorNote error={members.error} />
        {members.isPending && <p className="text-sm text-slate-500">Loading…</p>}
        {members.data && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr><th className="pb-2 font-medium">Person</th><th className="pb-2 font-medium">Role</th><th className="pb-2 font-medium">Functional roles</th><th className="pb-2 font-medium">Status</th><th className="pb-2 font-medium">Last sign-in</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {members.data.map((m) => <MemberRow key={m.user_id} m={m} myId={me.user.id} myRole={me.membership.role} />)}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <InviteForm myRole={me.membership.role} />
    </div>
  )
}
