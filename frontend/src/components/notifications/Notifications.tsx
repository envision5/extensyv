import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { BellRing, Plus, Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ErrorNote, Field, Input, Notice, Select, SkeletonList, Switch } from '../ui'
import { addRung, ladderFor, ladderProblem, looksLikeInternationalNumber, minutesLabel, removeRung, setWait, toggleChannel, urlBase64ToUint8Array, withLadder, type Urgency } from '../../lib/notifications'
import { when } from '../../lib/format'
import type { LadderRung, NotificationChannel, NotificationChannelKind, NotificationsOverview } from '../../types'
const KEY = ['notifications']
const PHONE_KINDS: NotificationChannelKind[] = ['whatsapp', 'sms', 'voice']
function useOverview() {
  return useQuery({ queryKey: KEY, queryFn: api.notifications })
}
function useRefresh() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: KEY })
}
// ----------------------------------------------------------------------------------------------- channels
function ChannelRow({ c }: { c: NotificationChannel }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [code, setCode] = useState('')
  const patch = useMutation({ mutationFn: (b: { notify?: boolean; reply?: boolean }) => api.patchChannel(c.id, b), onSuccess: refresh })
  const verify = useMutation({ mutationFn: () => api.verifyChannel(c.id, code.trim()), onSuccess: () => { setCode(''); refresh() } })
  const resend = useMutation({ mutationFn: () => api.resendCode(c.id) })
  const remove = useMutation({ mutationFn: () => api.removeChannel(c.id), onSuccess: refresh })
  return (
    <li className="space-y-2 px-3 py-3" data-testid={`channel-${c.kind}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-base font-medium text-fg">{t(`notifications.kind.${c.kind}`)}</span>
          <span className="font-mono text-sm text-muted">{c.hint}</span>
          <Badge tone={c.status === 'active' ? 'success' : 'warning'} dot={false}>{c.status === 'active' ? t('notifications.channels.active') : t('notifications.channels.pending')}</Badge>
          <Badge dot={false}>{t(`notifications.channels.assurance.${c.assurance}`)}</Badge>
        </div>
        <Button size="sm" variant="ghost" loading={remove.isPending} onClick={() => remove.mutate()} data-testid="channel-remove">
          <Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('notifications.channels.remove')}
        </Button>
      </div>
      {c.status === 'pending' ? (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (code.trim()) verify.mutate() }}>
          <Field label={t('notifications.channels.code')}>
            <Input inputMode="numeric" autoComplete="one-time-code" maxLength={10} value={code} onChange={(e) => setCode(e.target.value)} className="w-36 tabular-nums" data-testid="channel-code" />
          </Field>
          <Button type="submit" size="sm" variant="primary" loading={verify.isPending} disabled={!code.trim()} data-testid="channel-verify">{t('notifications.channels.verify')}</Button>
          <Button size="sm" variant="ghost" loading={resend.isPending} onClick={() => resend.mutate()}>{t('notifications.channels.resend')}</Button>
        </form>
      ) : (
        <div className="space-y-1">
          <Switch label={t('notifications.channels.notify')} checked={c.privileges.notify} onCheckedChange={(v) => patch.mutate({ notify: v })} />
          {c.can_reply && (
            <Switch label={t('notifications.channels.reply')} description={t('notifications.channels.replyHint')} checked={c.privileges.reply}
              disabled={!c.privileges.notify} onCheckedChange={(v) => patch.mutate({ reply: v })} data-testid="channel-reply" />
          )}
          <Switch label={t('notifications.channels.authorize')} description={t('notifications.channels.authorizeNo')} checked={false} disabled onCheckedChange={() => {}} />
        </div>
      )}
      <ErrorNote error={patch.error ?? verify.error ?? resend.error ?? remove.error} />
    </li>
  )
}
function PushButton({ configured }: { configured: boolean }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const enable = useMutation({
    mutationFn: async () => {
      const vapid = await api.vapid()
      if (!vapid.public_key) throw new Error(t('notifications.channels.notSetUp'))
      const reg = await navigator.serviceWorker.register('/sw.js')
      if ((await Notification.requestPermission()) !== 'granted') throw new Error(t('notifications.channels.pushBlocked'))
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(vapid.public_key) as BufferSource })
      return api.addChannel('push', JSON.stringify(sub.toJSON()))
    },
    onSuccess: refresh,
  })
  const supported = typeof navigator !== 'undefined' && 'serviceWorker' in navigator && typeof PushManager !== 'undefined'
  if (!configured) return null
  if (!supported) return <p className="text-sm text-muted">{t('notifications.channels.pushUnsupported')}</p>
  return (
    <div className="space-y-1">
      <Button size="sm" loading={enable.isPending} onClick={() => enable.mutate()} data-testid="enable-push"><BellRing aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('notifications.channels.enablePush')}</Button>
      <ErrorNote error={enable.error} />
    </div>
  )
}
function AddPhone({ data }: { data: NotificationsOverview }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const options = data.available.filter((a) => PHONE_KINDS.includes(a.kind) && a.configured)
  const [kind, setKind] = useState<NotificationChannelKind>(options[0]?.kind ?? 'whatsapp')
  const [number, setNumber] = useState('')
  const add = useMutation({ mutationFn: () => api.addChannel(kind, number), onSuccess: () => { setNumber(''); refresh() } })
  if (!options.length) return null
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (looksLikeInternationalNumber(number)) add.mutate() }}>
      <Field label={t('notifications.channels.kind')}>
        <Select value={kind} onChange={(e) => setKind(e.target.value as NotificationChannelKind)} data-testid="phone-kind">
          {options.map((o) => <option key={o.kind} value={o.kind}>{t(`notifications.kind.${o.kind}`)}</option>)}
        </Select>
      </Field>
      <Field label={t('notifications.channels.number')}>
        <Input type="tel" value={number} onChange={(e) => setNumber(e.target.value)} placeholder={t('notifications.channels.numberPlaceholder')} data-testid="phone-number" />
      </Field>
      <Button type="submit" size="sm" variant="primary" loading={add.isPending} disabled={!looksLikeInternationalNumber(number)} data-testid="phone-add">
        <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('notifications.channels.send')}
      </Button>
      <div className="w-full"><ErrorNote error={add.error} /></div>
    </form>
  )
}
function Channels({ data }: { data: NotificationsOverview }) {
  const { t } = useTranslation()
  const push = data.available.find((a) => a.kind === 'push')
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">{t('notifications.channels.hint')}</p>
      {data.channels.length === 0
        ? <p className="text-sm text-muted">{t('notifications.channels.none')}</p>
        : <ul className="divide-y divide-border rounded-md border border-border" data-testid="channels">{data.channels.map((c) => <ChannelRow key={c.id} c={c} />)}</ul>}
      <PushButton configured={!!push?.configured && !data.channels.some((c) => c.kind === 'push')} />
      <AddPhone data={data} />
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- the ladder
const URGENCIES: Urgency[] = ['normal', 'high']
function LadderEditor({ data }: { data: NotificationsOverview }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [urgency, setUrgency] = useState<Urgency>('normal')
  const shown = ladderFor(data.prefs.per_kind, urgency, data.defaults)
  const [draft, setDraft] = useState<LadderRung[]>(shown.ladder)
  useEffect(() => setDraft(ladderFor(data.prefs.per_kind, urgency, data.defaults).ladder), [data.prefs.per_kind, data.defaults, urgency])
  const kinds = useMemo(() => data.available.filter((a) => a.available), [data.available])
  const problem = ladderProblem(draft)
  const dirty = JSON.stringify(draft) !== JSON.stringify(shown.ladder)
  const save = useMutation({ mutationFn: (ladder: LadderRung[] | null) => api.savePrefs({ per_kind: withLadder(data.prefs.per_kind, urgency, ladder) }), onSuccess: refresh })
  const minutes = urgency === 'high' ? 60 : 600
  const preview = useQuery({
    queryKey: ['ladder-preview', urgency, JSON.stringify(draft), minutes],
    queryFn: () => api.previewLadder({ urgency, minutes_left: minutes, per_kind: withLadder(data.prefs.per_kind, urgency, draft) }),
    enabled: !problem,
  })
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">{t('notifications.ladder.hint')}</p>
      <div role="radiogroup" aria-label={t('notifications.ladder.title')} className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
        {URGENCIES.map((u) => (
          <button key={u} type="button" role="radio" aria-checked={urgency === u} onClick={() => setUrgency(u)} data-testid={`urgency-${u}`}
            className={`h-7 rounded-sm px-3 text-sm pointer-coarse:h-11 ${urgency === u ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg'}`}>{t(`notifications.ladder.urgency.${u}`)}</button>
        ))}
      </div>
      <p className="text-xs text-muted">{t('notifications.ladder.urgency.low')}: {t('notifications.ladder.lowHint')}</p>
      <Badge tone={shown.custom ? 'info' : 'neutral'} dot={false}>{shown.custom ? t('notifications.ladder.custom') : t('notifications.ladder.default')}</Badge>
      <ol className="space-y-2" data-testid="ladder">
        {draft.length === 0 && <li className="text-sm text-muted">{t('notifications.ladder.empty')}</li>}
        {draft.map((rung, i) => (
          <li key={i} className="rounded-md border border-border p-3" data-testid={`rung-${i}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-fg">{t('notifications.ladder.step', { n: i + 1 })}</span>
              <Button size="sm" variant="ghost" onClick={() => setDraft(removeRung(draft, i))} aria-label={t('notifications.ladder.removeStep')}><Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} /></Button>
            </div>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {data.available.map((a) => (
                <Checkbox key={a.kind} label={<>{t(`notifications.kind.${a.kind}`)}{!a.available && <span className="ml-1 text-xs text-muted">({t('notifications.ladder.unavailable')})</span>}</>}
                  checked={rung.channels.includes(a.kind)} disabled={!a.available && !rung.channels.includes(a.kind)}
                  onChange={(e) => setDraft(toggleChannel(draft, i, a.kind, e.target.checked))} />
              ))}
            </div>
            <label className="mt-2 flex items-center gap-2 text-sm text-muted">{t('notifications.ladder.wait')}
              <Input type="number" min={0} max={1440} value={rung.wait} onChange={(e) => setDraft(setWait(draft, i, Number(e.target.value)))} className="h-8 w-24 tabular-nums" aria-label={t('notifications.ladder.minutes')} />
              {t('notifications.ladder.minutes')}
            </label>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={() => setDraft(addRung(draft, kinds[0]?.kind ?? 'in_app'))} data-testid="add-rung"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('notifications.ladder.addStep')}</Button>
        <Button size="sm" variant="primary" disabled={!dirty || !!problem} loading={save.isPending} onClick={() => save.mutate(draft)} data-testid="save-ladder">{t('notifications.ladder.save')}</Button>
        {shown.custom && <Button size="sm" variant="ghost" loading={save.isPending} onClick={() => save.mutate(null)}>{t('notifications.ladder.useDefault')}</Button>}
        {save.isSuccess && !dirty && <span role="status" className="text-sm text-muted">{t('notifications.ladder.saved')}</span>}
      </div>
      <ErrorNote error={save.error} />
      {preview.data && (
        <div className="rounded-md bg-subtle px-3 py-2 text-sm" data-testid="ladder-preview">
          <p className="font-medium text-fg">{t('notifications.ladder.preview')}</p>
          <p className="text-xs text-muted">{t('notifications.ladder.previewHint', { minutes: minutesLabel(minutes) })}</p>
          <ul className="mt-1 space-y-0.5">
            {preview.data.steps.map((s) => (
              <li key={s.rung}>
                <span className="tabular-nums text-muted">{s.at_minute === 0 ? t('notifications.ladder.previewNow') : t('notifications.ladder.previewAt', { time: minutesLabel(s.at_minute) })}</span>
                {' · '}{s.owner_notice ? t('notifications.ladder.previewOwner') : s.channels.map((c) => t(`notifications.kind.${c}`)).join(', ')}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
// ----------------------------------------------------------------------------------------------- quiet hours, digest, pause
function Timing({ data }: { data: NotificationsOverview }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const p = data.prefs
  const [tz, setTz] = useState(p.timezone)
  const [quiet, setQuiet] = useState(!!p.quiet_hours)
  const [start, setStart] = useState(p.quiet_hours?.start ?? '22:00')
  const [end, setEnd] = useState(p.quiet_hours?.end ?? '07:00')
  const [digest, setDigest] = useState(p.digest_at)
  const [stakes, setStakes] = useState(p.reply_max_stakes)
  const save = useMutation({ mutationFn: (b: Parameters<typeof api.savePrefs>[0]) => api.savePrefs(b), onSuccess: refresh })
  const paused = p.paused_until && new Date(p.paused_until) > new Date()
  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone
  return (
    <div className="max-w-xl space-y-5">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate({ timezone: tz, quiet_hours: quiet ? { start, end } : null, digest_at: digest, reply_max_stakes: stakes }) }}>
        <Field label={t('notifications.timing.timezone')} hint={tz !== browserTz ? browserTz : undefined}>
          <Input value={tz} onChange={(e) => setTz(e.target.value)} list="timezones" data-testid="timezone" />
          <datalist id="timezones"><option value={browserTz} /><option value="UTC" /></datalist>
        </Field>
        <Switch label={t('notifications.timing.quiet')} description={t('notifications.timing.quietHint')} checked={quiet} onCheckedChange={setQuiet} data-testid="quiet-switch" />
        {quiet && (
          <div className="flex gap-3">
            <Field label={t('notifications.timing.from')}><Input type="time" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
            <Field label={t('notifications.timing.to')}><Input type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
          </div>
        )}
        <Field label={t('notifications.timing.digest')}><Input type="time" value={digest} onChange={(e) => setDigest(e.target.value)} className="w-32" /></Field>
        <Field label={t('notifications.timing.stakes')}>
          <Select value={stakes} onChange={(e) => setStakes(e.target.value as typeof stakes)} className="w-40">
            {data.stakes.map((s) => <option key={s} value={s}>{t(`notifications.timing.stake.${s}`)}</option>)}
          </Select>
        </Field>
        <ErrorNote error={save.error} />
        <div className="flex items-center gap-3">
          <Button type="submit" variant="primary" loading={save.isPending} data-testid="save-timing">{t('notifications.timing.save')}</Button>
          {save.isSuccess && <span role="status" className="text-sm text-muted">{t('notifications.timing.saved')}</span>}
        </div>
      </form>
      <div className="space-y-2">
        <h3 className="text-base font-medium text-fg">{t('notifications.timing.pause')}</h3>
        <p className="text-sm text-muted">{t('notifications.timing.pauseHint')}</p>
        {paused ? (
          <Notice tone="warning" role="status">
            {t('notifications.timing.pausedUntil', { when: when(p.paused_until!) })}{' '}
            <Button size="sm" onClick={() => save.mutate({ paused_until: null })} data-testid="resume">{t('notifications.timing.resume')}</Button>
          </Notice>
        ) : (
          <div className="flex flex-wrap gap-2">
            {(['1', '4', '24', '168'] as const).map((hrs) => (
              <Button key={hrs} size="sm" onClick={() => save.mutate({ paused_until: new Date(Date.now() + Number(hrs) * 3600_000).toISOString() })} data-testid={`pause-${hrs}`}>
                {t(`notifications.timing.pauseFor.${hrs}`)}
              </Button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
export function NotificationSettings() {
  const { t } = useTranslation()
  const q = useOverview()
  if (q.isPending) return <SkeletonList rows={3} />
  if (q.error) return <ErrorNote error={q.error} />
  return (
    <div className="space-y-8" data-testid="notification-settings">
      <section aria-labelledby="n-ch" className="space-y-3"><h3 id="n-ch" className="text-base font-medium text-fg">{t('notifications.channels.title')}</h3><Channels data={q.data} /></section>
      <section aria-labelledby="n-ld" className="space-y-3"><h3 id="n-ld" className="text-base font-medium text-fg">{t('notifications.ladder.title')}</h3><LadderEditor data={q.data} /></section>
      <section aria-labelledby="n-tm" className="space-y-3"><h3 id="n-tm" className="text-base font-medium text-fg">{t('notifications.timing.title')}</h3><Timing data={q.data} /></section>
    </div>
  )
}
