import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Clock, Mail, UserPlus, UserRoundX } from 'lucide-react'
import { api, isMissing, optional } from '../../api/client'
import { day, fullDate, type Tone } from '../../lib/format'
import type { Guest, Extensyv } from '../../types'
import {
  Avatar, Badge, Button, ConfirmButton, Dialog, EmptyState, ErrorNote, Field, Input, PanelHeader, Select, SkeletonList, Tooltip, useToast,
} from '../ui'

/** Marks an external guest wherever people are listed. */
export function GuestChip() {
  const { t } = useTranslation()
  return <Badge dot={false} className="border border-border bg-transparent" data-testid="guest-chip">{t('guests.chip')}</Badge>
}

const STATUS_TONE: Record<Guest['status'], Tone> = { active: 'success', revoked: 'neutral', expired: 'warning' }

/** The guest grants of an Extensyv, for its owner and admins only (the endpoint is owner/admin-only; elsewhere use
 * `participants[].is_guest`). Hidden on servers without the endpoint. */
export function useGuests(extensyvId: string, enabled = true) {
  const q = useQuery({ queryKey: ['guests', extensyvId], queryFn: () => api.guests(extensyvId), enabled, ...optional })
  return { ...q, missing: isMissing(q.error) || (q.error as { status?: number } | null)?.status === 403 }
}

function InviteDialog({ m, open, onClose }: { m: Extensyv; open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [level, setLevel] = useState<'consulted' | 'informed'>('consulted')
  const [days, setDays] = useState('')
  const invite = useMutation({
    mutationFn: () => api.inviteGuest(m.id, { email: email.trim(), name: name.trim() || undefined, authority_level: level, expires_in_days: days ? Number(days) : undefined }),
    onSuccess: (g) => {
      toast(t('guests.invited', { email: g.email ?? email }), 'success')
      setEmail(''); setName(''); setDays('')
      qc.invalidateQueries({ queryKey: ['guests', m.id] })
      qc.invalidateQueries({ queryKey: ['extensyv', m.id] })
      onClose()
    },
  })
  const valid = /^\S+@\S+\.\S+$/.test(email.trim())
  return (
    <Dialog open={open} onClose={onClose} title={t('guests.inviteTitle')} description={t('guests.inviteBody')}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" disabled={!valid} loading={invite.isPending} onClick={() => invite.mutate()} data-testid="guest-send">{t('guests.send')}</Button>
      </>}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (valid) invite.mutate() }}>
        <Field label={t('guests.email')}><Input type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} data-testid="guest-email" autoFocus /></Field>
        <Field label={t('guests.name')} optional><Input value={name} onChange={(e) => setName(e.target.value)} data-testid="guest-name" maxLength={120} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('guests.authority')} hint={t('guests.authorityHint')}>
            <Select value={level} onChange={(e) => setLevel(e.target.value as 'consulted' | 'informed')} data-testid="guest-level">
              <option value="consulted">{t('authority.consulted')}</option>
              <option value="informed">{t('authority.informed')}</option>
            </Select>
          </Field>
          <Field label={t('guests.expires')} hint={t('guests.expiresHint')} optional>
            <Input type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} className="tabular-nums" />
          </Field>
        </div>
        <ErrorNote error={invite.error} />
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

/** Guests of an Extensyv: who, what they may do, until when; revoke and resend the sign-in link. */
export function GuestPanel({ m, canManage }: { m: Extensyv; canManage: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const guests = useGuests(m.id)
  const revoke = useMutation({
    mutationFn: (uid: string) => api.revokeGuest(m.id, uid),
    onSuccess: () => toast(t('guests.revoked'), 'success'),
    onError: (e) => toast((e as Error).message, 'danger'),
    onSettled: () => { qc.invalidateQueries({ queryKey: ['guests', m.id] }); qc.invalidateQueries({ queryKey: ['extensyv', m.id] }) },
  })
  const resend = useMutation({
    mutationFn: (uid: string) => api.resendGuestLink(m.id, uid),
    onSuccess: () => toast(t('guests.resent'), 'success'),
    onError: (e) => toast((e as Error).message, 'danger'),
  })
  if (guests.missing) return null
  const canInvite = canManage && m.status === 'setup'
  const list = guests.data ?? []
  return (
    <section aria-labelledby="guests-heading" className="border-t border-border" data-testid="guests">
      <PanelHeader id="guests-heading" title={t('guests.title', { count: list.length })}
        action={canInvite && <Button size="sm" onClick={() => setOpen(true)} data-testid="invite-guest"><UserPlus aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('guests.invite')}</Button>} />
      {guests.isPending && <SkeletonList rows={1} />}
      {guests.data && list.length === 0 && (
        <EmptyState compact icon={UserPlus} title={t('guests.emptyTitle')}>{canInvite ? t('guests.emptyBody') : m.status === 'setup' ? t('guests.emptyNoRights') : t('guests.closed')}</EmptyState>
      )}
      {list.length > 0 && (
        <ul className="divide-y divide-border" data-testid="guest-list">
          {list.map((g) => (
            <li key={g.user_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5" data-testid="guest-row">
              <Avatar name={g.name} size="sm" />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 text-base"><span className="truncate font-medium text-fg">{g.name}</span><GuestChip /></p>
                <p className="truncate text-sm text-muted">{g.email} · {t(`authority.${g.authority_level}`)}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={STATUS_TONE[g.status]} data-testid="guest-status">{t(`guests.status.${g.status}`)}</Badge>
                <Tooltip content={fullDate(g.expires_at)}>
                  <span className="inline-flex items-center gap-1 text-xs text-muted tabular-nums"><Clock aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />
                    {g.status === 'revoked' ? t('guests.revokedOn', { date: day(g.revoked_at) }) : t('guests.until', { date: day(g.expires_at) })}</span>
                </Tooltip>
                {canManage && g.status === 'active' && (
                  <>
                    <Button size="sm" variant="ghost" onClick={() => resend.mutate(g.user_id)} loading={resend.isPending && resend.variables === g.user_id}>
                      <Mail aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('guests.resend')}
                    </Button>
                    <ConfirmButton size="sm" variant="danger" title={t('guests.revokeTitle', { name: g.name })} body={t('guests.revokeBody')} confirmLabel={t('guests.revoke')} onConfirm={() => revoke.mutate(g.user_id)}>
                      <UserRoundX aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('guests.revoke')}
                    </ConfirmButton>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <InviteDialog m={m} open={open} onClose={() => setOpen(false)} />
    </section>
  )
}
