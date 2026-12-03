import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, Clock, FileSignature, Hourglass, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import { api, useMe } from '../../api/client'
import { nameMatches, signatureTone } from '../../lib/followups'
import { shortHash } from '../../lib/flows'
import { fullDate } from '../../lib/format'
import type { SignatureCheck, SignatureRequest, Signer } from '../../types'
import { Badge, Button, Checkbox, Dialog, ErrorNote, Field, Input, Notice, Progress, RelTime, Select, Switch, Textarea, Avatar, cn, useToast } from '../ui'
import { useRefreshFollowups } from './shared'
const stateTone = { signed: 'success', declined: 'danger', pending: 'info', queued: 'neutral' } as const
function SignerRow({ s }: { s: Signer }) {
  const { t } = useTranslation()
  const Icon = s.state === 'signed' ? Check : s.state === 'declined' ? X : s.state === 'queued' ? Clock : Hourglass
  return (
    <li className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm" data-testid="signer" data-state={s.state}>
      <Avatar name={s.name} size="sm" /><span className="font-medium text-fg">{s.name}</span>
      {s.role && <span className="text-muted">{s.role}</span>}
      <span className="flex-1" />
      {s.at && <span className="text-muted"><RelTime iso={s.at} /></span>}
      <Badge tone={stateTone[s.state]} icon={Icon}>{t(`followups.signature.state.${s.state}`)}</Badge>
      {s.typed_name && <span className="basis-full pl-9 text-xs text-muted">{t('followups.signature.signedAs', { name: s.typed_name })}{s.seal && ` · ${t('followups.signature.seal', { seal: s.seal })}`}</span>}
      {s.reason && <span className="basis-full pl-9 text-xs text-fg">{s.reason}</span>}
    </li>
  )
}
/** The signer's own form: their name as typed, the statement that they mean it, and the hash of the text on the screen. */
function SignForm({ r, extensyvId }: { r: SignatureRequest; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const myName = useMe().data?.user.name ?? ''
  const refresh = useRefreshFollowups()
  const [name, setName] = useState('')
  const [intent, setIntent] = useState(false)
  const [declining, setDeclining] = useState(false)
  const [reason, setReason] = useState('')
  const sign = useMutation({
    mutationFn: () => api.sign(extensyvId, r.id, { typed_name: name.trim(), body_hash: r.body_hash, intent }),
    onSuccess: () => toast(t('followups.signature.signed'), 'success'), onSettled: refresh,
  })
  const decline = useMutation({ mutationFn: () => api.declineSignature(extensyvId, r.id, reason.trim()), onSuccess: () => setDeclining(false), onSettled: refresh })
  const ok = nameMatches(name, myName) && intent
  return (
    <div className="space-y-3 rounded-lg border border-border-strong bg-subtle/40 p-3" data-testid="sign-form">
      <p className="text-sm text-muted">{t('followups.signature.signNote')}</p>
      <Field label={t('followups.signature.typeName', { name: myName })}>
        <Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" aria-invalid={name !== '' && !nameMatches(name, myName)} data-testid="sign-name" />
      </Field>
      <Checkbox checked={intent} onChange={(e) => setIntent(e.target.checked)} label={t('followups.signature.intent')} data-testid="sign-intent" />
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={!ok} loading={sign.isPending} onClick={() => sign.mutate()} data-testid="sign-send"><FileSignature aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('followups.signature.sign')}</Button>
        <Button variant="ghost" onClick={() => setDeclining(true)} data-testid="sign-decline">{t('followups.signature.decline')}</Button>
        <span className="font-mono text-xs text-faint" title={r.body_hash}>{t('followups.signature.hash', { hash: shortHash(r.body_hash) })}</span>
      </div>
      <ErrorNote error={sign.error} />
      <Dialog open={declining} onClose={() => setDeclining(false)} title={t('followups.signature.declineTitle')} description={t('followups.signature.declineBody')}
        footer={<><Button variant="ghost" onClick={() => setDeclining(false)}>{t('common.cancel')}</Button><Button variant="danger" loading={decline.isPending} onClick={() => decline.mutate()} data-testid="decline-confirm">{t('followups.signature.decline')}</Button></>}>
        <Field label={t('followups.signature.reason')} optional><Textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} /></Field>
        <div className="mt-2 empty:hidden"><ErrorNote error={decline.error} /></div>
      </Dialog>
    </div>
  )
}
function VerifyPanel({ r, extensyvId }: { r: SignatureRequest; extensyvId: string }) {
  const { t } = useTranslation()
  const [check, setCheck] = useState<SignatureCheck | null>(null)
  const run = useMutation({ mutationFn: () => api.verifySignatures(extensyvId, r.id), onSuccess: setCheck })
  return (
    <div className="space-y-2">
      <Button size="sm" variant="ghost" loading={run.isPending} onClick={() => run.mutate()} data-testid="verify-signatures"><ShieldCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('followups.signature.verify')}</Button>
      {check && (
        <Notice tone={check.ok ? 'success' : 'danger'} data-testid="verify-result">
          <span className="flex items-center gap-2">{check.ok ? <ShieldCheck aria-hidden className="h-4 w-4" /> : <ShieldAlert aria-hidden className="h-4 w-4" />}
            {check.ok ? t('followups.signature.verifyOk', { count: check.signatures.length }) : t(`followups.signature.verifyBad.${check.reason ?? 'signature_mismatch'}`)}</span>
        </Notice>
      )}
      <ErrorNote error={run.error} />
    </div>
  )
}
/** One request: the document as signed, who has answered, the signer's own form, and a check anyone can run. */
export function SignatureCard({ r, extensyvId, isOwner }: { r: SignatureRequest; extensyvId: string; isOwner: boolean }) {
  const { t } = useTranslation()
  const refresh = useRefreshFollowups()
  const cancel = useMutation({ mutationFn: () => api.cancelSignatures(extensyvId, r.id), onSettled: refresh })
  return (
    <article className="px-4 py-4" data-testid="signature" data-status={r.status} aria-label={r.title}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="flex flex-wrap items-center gap-2 text-md font-medium text-fg"><FileSignature aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{r.title}</h3>
        <Badge tone={signatureTone[r.status]}>{t(`followups.signature.status.${r.status}`)}</Badge>
      </div>
      <p className="mt-1 flex flex-wrap gap-x-3 text-sm text-muted">
        <span>{r.ordered ? t('followups.signature.inOrder') : t('followups.signature.anyOrder')}</span>
        {r.due_at && r.status === 'open' && <span>{t('followups.signature.due')} <RelTime iso={r.due_at} /></span>}
        <span className="tabular-nums">{t('followups.signature.progress', { signed: r.signed, total: r.signers.length })}</span>
        <span className="font-mono text-xs" title={r.body_hash}>{shortHash(r.body_hash)}</span>
      </p>
      <div className="mt-2"><Progress value={r.signed} total={Math.max(1, r.signers.length)} /></div>
      <details className="mt-3 rounded-lg border border-border" open={r.can_sign}>
        <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-fg">{t('followups.signature.document')}</summary>
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap border-t border-border px-3 py-3 font-sans text-base text-fg" data-testid="signature-body">{r.body}</pre>
      </details>
      <ul className="mt-3 divide-y divide-border rounded-lg border border-border">{r.signers.map((s) => <SignerRow key={s.user_id} s={s} />)}</ul>
      {r.can_sign && <div className="mt-3"><SignForm r={r} extensyvId={extensyvId} /></div>}
      {r.status === 'declined' && <Notice tone="danger" className="mt-3">{t('followups.signature.declinedNote')}</Notice>}
      {r.status === 'completed' && r.evidence_hash && <p className="mt-3 break-all font-mono text-xs text-faint" title={r.evidence_hash}>{t('followups.signature.evidence')}: {r.evidence_hash}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {(r.status === 'completed' || r.status === 'declined' || r.signed > 0) && <VerifyPanel r={r} extensyvId={extensyvId} />}
        {isOwner && r.status === 'open' && <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()} data-testid="signature-cancel">{t('followups.signature.cancel')}</Button>}
      </div>
      <ErrorNote error={cancel.error} />
      <p className="mt-2 text-xs text-faint">{r.created_by_name && t('followups.createdBy', { name: r.created_by_name })} · {fullDate(r.created_at)}</p>
    </article>
  )
}
interface SignerPick { id: string; role: string }
/** Ask people to sign. The text is fixed when the request goes out: to change it, cancel and ask again. */
export function SignatureDialog({ open, onClose, extensyvId, people }: { open: boolean; onClose: () => void; extensyvId: string; people: { id: string; name: string }[] }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [title, setTitle] = useState('')
  const [source, setSource] = useState<'text' | 'minutes'>('text')
  const [body, setBody] = useState('')
  const [picked, setPicked] = useState<SignerPick[]>([])
  const [ordered, setOrdered] = useState(false)
  const [due, setDue] = useState('')
  const on = (id: string) => picked.find((p) => p.id === id)
  const ready = title.trim() && picked.length > 0 && (source === 'minutes' || body.trim())
  const create = useMutation({
    mutationFn: () => api.requestSignatures(extensyvId, {
      title: title.trim(), source, ...(source === 'text' ? { body: body.trim() } : {}), ordered,
      signers: picked.map((p) => (p.role.trim() ? { user_id: p.id, role: p.role.trim() } : p.id)), due_at: due ? new Date(due).toISOString() : null,
    }),
    onSuccess: () => { toast(t('followups.signature.requested'), 'success'); onClose() }, onSettled: refresh,
  })
  return (
    <Dialog open={open} onClose={onClose} size="lg" title={t('followups.signature.newTitle')} description={t('followups.signature.newBody')}
      footer={<><Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button><Button variant="primary" disabled={!ready} loading={create.isPending} onClick={() => create.mutate()} data-testid="signature-create">{t('followups.signature.send')}</Button></>}>
      <div className="space-y-4" data-testid="signature-form">
        <Field label={t('followups.signature.titleLabel')}><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} data-testid="signature-title" /></Field>
        <Field label={t('followups.signature.sourceLabel')}>
          <Select value={source} onChange={(e) => setSource(e.target.value as 'text' | 'minutes')} data-testid="signature-source">
            <option value="text">{t('followups.signature.source.text')}</option><option value="minutes">{t('followups.signature.source.minutes')}</option>
          </Select>
        </Field>
        {source === 'text' && <Field label={t('followups.signature.bodyLabel')} hint={t('followups.signature.bodyHint')}><Textarea rows={8} value={body} onChange={(e) => setBody(e.target.value)} maxLength={200000} data-testid="signature-text" /></Field>}
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-fg">{t('followups.signature.signers')}</legend>
          <div className="space-y-1">
            {people.map((p) => (
              <div key={p.id} className={cn('grid items-center gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,12rem)]')}>
                <Checkbox label={p.name} checked={!!on(p.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, { id: p.id, role: '' }] : picked.filter((x) => x.id !== p.id))} data-testid={`signer-${p.id}`} />
                {on(p.id) && <Input aria-label={t('followups.signature.roleFor', { name: p.name })} placeholder={t('followups.signature.rolePlaceholder')} value={on(p.id)!.role} maxLength={60}
                  onChange={(e) => setPicked(picked.map((x) => (x.id === p.id ? { ...x, role: e.target.value } : x)))} />}
              </div>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          <Switch checked={ordered} onCheckedChange={setOrdered} label={t('followups.signature.orderedLabel')} description={t('followups.signature.orderedHint')} />
          <Field label={t('followups.signature.dueLabel')} optional><Input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
        </div>
        <Notice tone="neutral">{t('followups.signature.legal')}</Notice>
        <ErrorNote error={create.error} />
      </div>
    </Dialog>
  )
}
