import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, FileSignature, FileText, Inbox as InboxIcon, MessageCircleQuestionMark, PanelTopClose, PanelTopOpen } from 'lucide-react'
import { api } from '../api/client'
import { useAnsweredCards, useAnsweredCheckins, usePendingCards, usePendingCheckins } from '../api/queries'
import Card from '../components/Card'
import VotePanel from '../components/governance/VotePanel'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import {
  Badge, Button, EmptyState, ErrorNote, ErrorState, IconButton, Input, Kbd, Panel, RelTime, SkeletonList, Tooltip, cn, useToast,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { isTyping } from '../components/shell/AppShell'
import { fullDate, relTime } from '../lib/format'
import { setInboxHeading, useInboxHeading } from '../lib/theme'
import type { CardView, CheckIn } from '../types'

interface Item { key: string; at: string; card?: CardView; checkin?: CheckIn }
const cardItem = (c: CardView): Item => ({ key: `card-${c.id}`, at: c.response_at ?? c.shown_at, card: c })
const checkinItem = (c: CheckIn): Item => ({ key: `checkin-${c.id}`, at: c.answered_at ?? c.asked_at, checkin: c })
const byNewest = (a: Item, b: Item) => b.at.localeCompare(a.at)

function ListRow({ item, selected, onSelect }: { item: Item; selected: boolean; onSelect: () => void }) {
  const { t } = useTranslation()
  const c = item.card
  const q = item.checkin
  const unread = c ? c.status === 'pending' && !c.viewed_at : q ? q.status === 'pending' || q.status === 'defaulted' : false
  return (
    <li>
      <button
        type="button" onClick={onSelect} data-testid="inbox-item" aria-current={selected ? 'true' : undefined} data-key={item.key}
        className={cn(
          'relative flex w-full gap-2.5 border-l-2 py-2.5 pr-3 pl-3 text-left transition-colors',
          selected ? 'border-l-fg bg-selected' : 'border-l-transparent hover:bg-hover',
        )}
      >
        <span aria-hidden className={cn('mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full', unread ? 'bg-info' : 'bg-transparent')} />
        {unread && <span className="sr-only">{t('inbox.unread')} </span>}
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-2">
            <span className={cn('truncate text-base', unread ? 'font-semibold text-fg' : 'text-fg')}>{c ? c.decision_title : q!.decision_title ?? t('inbox.agentAsks')}</span>
            <time className="shrink-0 text-xs text-muted tabular-nums" dateTime={item.at} title={fullDate(item.at)}>{relTime(item.at)}</time>
          </span>
          <span className="mt-0.5 flex items-center gap-1.5 truncate text-sm text-muted">
            {c ? <FileSignature aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} /> : <MessageCircleQuestionMark aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />}
            <span className="truncate">
              {c ? (c.payload.vote ? i18n.t('inbox.vote') : c.card_type === 'disagreement' ? i18n.t('inbox.disagree') : i18n.t('inbox.recommendation')) : i18n.t('inbox.checkin')}
              {c?.extensyv_title && ` · ${c.extensyv_title}`}
            </span>
          </span>
          {c && <span className="mt-0.5 line-clamp-1 text-sm text-muted">{c.payload.summary}</span>}
          {q && <span className="mt-0.5 line-clamp-1 text-sm text-muted">{q.question}</span>}
          {c?.response && <Badge className="mt-1.5" tone={c.response === 'approve' ? 'success' : 'neutral'}>{i18n.t(`inbox.response.${c.response}`)}</Badge>}
        </span>
      </button>
    </li>
  )
}

function CheckinDetail({ c }: { c: CheckIn }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [text, setText] = useState('')
  const answer = useMutation({
    mutationFn: (a: string) => api.answerCheckin(c.id, a),
    onSuccess: () => toast(t('inbox.answerSent'), 'success'),
    onSettled: () => qc.invalidateQueries({ queryKey: ['checkins'] }),
  })
  const open = c.status === 'pending' || c.status === 'defaulted'
  return (
    <article className="rounded-lg border border-border bg-panel p-5 shadow-panel" data-testid="checkin">
      <p className="text-xs font-medium text-muted">{t('inbox.agentAsks')} · {c.decision_title}</p>
      <h2 className="mt-2 text-lg font-semibold text-fg">{c.question}</h2>
      <p className="mt-1 text-sm text-muted">
        {t('inbox.asked')} <RelTime iso={c.asked_at} />{c.expires_at && <> · {t('inbox.expires')} <RelTime iso={c.expires_at} /></>}
        {c.status === 'defaulted' && ` · ${t('inbox.defaulted')}`}
      </p>
      {c.default_answer && (
        <p className="mt-3 rounded-md border border-border bg-subtle/60 px-3 py-2 text-sm text-fg" data-testid="checkin-default">
          <span className="text-muted">{t('inbox.agentDefault')}</span> <span className="font-medium">{c.default_answer}</span>
        </p>
      )}
      {open ? (
        <form className="mt-4 space-y-3" onSubmit={(e) => { e.preventDefault(); if (text.trim()) answer.mutate(text.trim()) }}>
          {(c.options?.length ?? 0) > 0 && (
            <div className="flex flex-wrap gap-2">
              {c.options!.map((o) => (
                <Button key={o} disabled={answer.isPending} onClick={() => answer.mutate(o)}>
                  {o}{c.default_answer === o && <span className="text-xs text-muted">{t('inbox.default')}</span>}
                </Button>
              ))}
            </div>
          )}
          <div className="flex gap-2">
            <label htmlFor={`a-${c.id}`} className="sr-only">{t('inbox.yourAnswer')}</label>
            <Input id={`a-${c.id}`} value={text} onChange={(e) => setText(e.target.value)} placeholder={t('inbox.ownWords')} />
            <Button type="submit" variant="primary" disabled={!text.trim()} loading={answer.isPending}>{t('room.send')}</Button>
          </div>
          {c.default_answer && <p className="text-xs text-muted">{t('inbox.proceedsWith', { answer: c.default_answer })}</p>}
          <ErrorNote error={answer.error} />
        </form>
      ) : (
        <p className="mt-4 rounded-md bg-subtle px-3 py-2 text-base text-fg"><span className="text-muted">{t('inbox.youAnswered')}</span> {c.answer ?? '—'}</p>
      )}
    </article>
  )
}

/** Cards and check-ins, like a mail client: the list on the left, the selected item on the right, all in the URL. */
export default function Inbox() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const filter = params.get('filter') === 'answered' ? 'answered' : 'pending'
  const pending = usePendingCards()
  const answered = useAnsweredCards()
  const checkins = usePendingCheckins()
  const oldCheckins = useAnsweredCheckins(filter === 'answered')
  // A space that closed tells its people what it produced. These are notices, not asks: they never block the list.
  const pings = useQuery({ queryKey: ['pings'], queryFn: api.pings })
  const outcomes = useMemo(() => (pings.data ?? []).filter((p) => p.kind === 'outcome_ready'), [pings.data])
  const detail = useRef<HTMLDivElement>(null)
  const heading = useInboxHeading()
  const [errorFor, setErrorFor] = useState<{ id: string; error: unknown } | null>(null)
  useBreadcrumbs([{ label: t('nav.inbox') }])

  const respond = useMutation({
    mutationFn: (v: { id: string; response: 'approve' | 'object' | 'takeover'; option?: string; note?: string }) =>
      api.respond(v.id, v.response, v.option, v.note),
    onMutate: () => setErrorFor(null),
    onSuccess: (_, v) => toast(t(`inbox.done.${v.response}`), v.response === 'approve' ? 'success' : 'neutral'),
    onError: (error, v) => setErrorFor({ id: v.id, error }),
    onSettled: () => {
      for (const k of ['cards', 'decision', 'decisions', 'extensyvs', 'ledger', 'trust']) qc.invalidateQueries({ queryKey: [k] })
    },
  })

  const pendingItems = useMemo(() => [
    ...(checkins.data ?? []).filter((c) => c.status === 'pending' || c.status === 'defaulted').map(checkinItem).sort(byNewest),
    ...(pending.data ?? []).map(cardItem).sort(byNewest),
  ], [checkins.data, pending.data])
  const answeredItems = useMemo(() => [
    ...(answered.data ?? []).map(cardItem),
    ...(oldCheckins.data ?? []).map(checkinItem),
  ].sort(byNewest), [answered.data, oldCheckins.data])
  const list = filter === 'pending' ? pendingItems : answeredItems
  const all = useMemo(() => [...pendingItems, ...answeredItems], [pendingItems, answeredItems])

  // the selection: the item in the URL; when its card was answered and a revised card for the same decision has
  // arrived, follow it there; otherwise the first item of the list
  const wanted = params.get('item')
  const selected = useMemo(() => {
    const hit = wanted ? all.find((i) => i.key === wanted) : undefined
    if (hit?.card && hit.card.status !== 'pending') {
      const same = all.filter((i) => i.card && i.card.decision_id === hit.card!.decision_id)
      const open = same.find((i) => i.card!.status === 'pending')
      if (open) return open
      return same.reduce((a, b) => (b.card!.iteration > a.card!.iteration ? b : a), hit)
    }
    return hit ?? (wanted ? undefined : list[0])
  }, [wanted, all, list])
  // looking at it is an acknowledgement: the ladder stops climbing for what the person has opened
  useEffect(() => {
    if (selected?.card?.status === 'pending') void api.ackPing('card', selected.card.id).catch(() => undefined)
    else if (selected?.checkin && (selected.checkin.status === 'pending' || selected.checkin.status === 'defaulted')) void api.ackPing('checkin', selected.checkin.id).catch(() => undefined)
  }, [selected?.key]) // eslint-disable-line react-hooks/exhaustive-deps
  // keep the URL on the card actually shown, so reload and back land on it
  useEffect(() => {
    if (wanted && selected && selected.key !== wanted) {
      const next = new URLSearchParams(params)
      next.set('item', selected.key)
      setParams(next, { replace: true })
    }
  }, [wanted, selected, params, setParams])

  const select = (key: string, focus = false) => {
    const next = new URLSearchParams(params)
    next.set('item', key)
    setParams(next, { replace: true })
    if (focus) requestAnimationFrame(() => detail.current?.focus())
  }
  const setFilter = (f: 'pending' | 'answered') => {
    const next = new URLSearchParams()
    if (f === 'answered') next.set('filter', f)
    setParams(next, { replace: true })
  }

  // j / k move, Enter opens, a / o / t answer the selected card
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target) || document.querySelector('[role="dialog"],[role="menu"]')) return
      // the clerk's panel is open: reading and typing there must not approve, object or move the selection
      if ((e.target as HTMLElement | null)?.closest?.('[data-testid="ask-clerk"]')) return
      const i = list.findIndex((x) => x.key === selected?.key)
      if (e.key === 'j' || e.key === 'k') {
        const n = list[Math.min(Math.max(i + (e.key === 'j' ? 1 : -1), 0), list.length - 1)]
        if (n) { e.preventDefault(); select(n.key) }
      } else if (e.key === 'Enter' && selected && (e.target as HTMLElement)?.dataset?.key === undefined) {
        e.preventDefault(); detail.current?.focus()
      } else if (selected?.card?.status === 'pending' && ['a', 'o', 't'].includes(e.key)) {
        const root = detail.current
        const target = e.key === 'a'
          ? root?.querySelectorAll<HTMLButtonElement>('[data-testid^="card-approve-"]:not(:disabled)')
          : root?.querySelectorAll<HTMLButtonElement>(`[data-testid="${e.key === 'o' ? 'card-object' : 'card-takeover'}"]`)
        if (target && target.length === 1) { e.preventDefault(); target[0].click() }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  const loading = pending.isPending
  const n = pendingItems.length
  const listTestId = filter === 'pending' ? 'pending-cards' : 'answered-cards'
  return (
    // From lg the page is exactly as tall as the area under the top bar (100dvh - 48px bar - 24px top padding - 16px
    // bottom gap; -mb-12 takes 48px back from the shell's pb-16), so the shell does not scroll and only the list and
    // the selected item do. Below lg everything stacks and the shell scrolls as usual.
    <div className="flex flex-col lg:-mb-12 lg:h-[calc(100dvh-88px)] lg:min-h-[420px]">
      {/* one line: the heading and, beside it, what the inbox is for. From lg the person can hide it (the toggle sits in
          the list's tab strip) and the panels take its place; the h1 stays for screen readers. */}
      <header
        id="inbox-heading" data-testid="inbox-heading"
        className={cn('mb-3 flex shrink-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 lg:flex-nowrap', !heading && 'lg:sr-only')}
      >
        <h1 className="shrink-0 text-lg font-semibold text-fg">{n === 0 ? t('nav.inbox') : t('inbox.waiting', { count: n })}</h1>
        <p className="min-w-0 text-sm text-muted lg:truncate" title={t('inbox.lead')}>{t('inbox.lead')}</p>
      </header>
      {outcomes.length > 0 && (
        <div className="mb-3 shrink-0 space-y-1.5" data-testid="outcome-notices">
          {outcomes.slice(0, 3).map((p) => (
            <div key={p.id} className="flex items-start gap-2 rounded-md border border-border bg-subtle px-3 py-2">
              <FileText aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
              <div className="min-w-0 flex-1">
                <p className="text-sm text-fg">{p.title}</p>
                <Link
                  to={p.path} className="text-xs font-medium text-accent hover:underline"
                  onClick={() => void api.ackPing('extensyv', p.ref_id).catch(() => undefined)}
                >
                  {t('inbox.readRecord')}
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="grid gap-4 lg:min-h-0 lg:flex-1 lg:grid-cols-[22rem_minmax(0,1fr)] lg:grid-rows-[minmax(0,1fr)]">
        <Panel className={cn('flex min-h-0 flex-col overflow-hidden', selected && wanted && 'max-lg:hidden')}>
          <div role="tablist" aria-label={t('inbox.show')} className="flex h-10 shrink-0 items-center gap-1 border-b border-border px-2">
            {(['pending', 'answered'] as const).map((f) => (
              <button
                key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)} data-testid={`inbox-filter-${f}`}
                className={cn('h-7 rounded-md px-2.5 text-sm pointer-coarse:h-11', filter === f ? 'bg-selected font-medium text-fg' : 'text-muted hover:bg-hover hover:text-fg')}
              >
                {f === 'pending' ? `${t('inbox.pending')}${n ? ` · ${n}` : ''}` : t('inbox.answered')}
              </button>
            ))}
            <div className="ml-auto hidden items-center gap-1 lg:flex">
              <Tooltip content={<span>{t('inbox.keysMove')} <Kbd>J</Kbd> <Kbd>K</Kbd>, {t('inbox.keysAnswer')} <Kbd>A</Kbd> <Kbd>O</Kbd> <Kbd>T</Kbd></span>}>
                <span className="flex items-center gap-0.5 text-xs text-faint" tabIndex={0} aria-label={t('inbox.keysAria')}><Kbd>J</Kbd><Kbd>K</Kbd></span>
              </Tooltip>
              <Tooltip content={heading ? t('inbox.hideHeading') : t('inbox.showHeading')}>
                <IconButton
                  size="sm" aria-label={heading ? t('inbox.hideHeading') : t('inbox.showHeading')}
                  aria-expanded={heading} aria-controls="inbox-heading" data-testid="inbox-heading-toggle"
                  onClick={() => setInboxHeading(!heading)}
                >
                  {heading ? <PanelTopClose aria-hidden className="h-4 w-4" strokeWidth={1.5} /> : <PanelTopOpen aria-hidden className="h-4 w-4" strokeWidth={1.5} />}
                </IconButton>
              </Tooltip>
            </div>
          </div>
          <div className="relative min-h-0 flex-1 overflow-y-auto">
            {loading && <SkeletonList rows={4} />}
            {pending.error && !pending.data && <ErrorState error={pending.error} onRetry={() => pending.refetch()} />}
            {!loading && list.length === 0 && (
              filter === 'pending'
                ? <EmptyState compact ghost title={t('inbox.emptyTitle')} action={<Button size="sm" onClick={() => setFilter('answered')}>{t('inbox.seeAnswered')}</Button>}>{t('inbox.emptyBody')}</EmptyState>
                : <EmptyState compact icon={InboxIcon} title={t('inbox.noAnswered')}>{t('inbox.noAnsweredBody')}</EmptyState>
            )}
            {list.length > 0 && (
              <ul className="divide-y divide-border" data-testid={listTestId} aria-label={filter === 'pending' ? t('inbox.pending') : t('inbox.answered')}>
                {list.map((i) => <ListRow key={i.key} item={i} selected={selected?.key === i.key} onSelect={() => select(i.key)} />)}
              </ul>
            )}
          </div>
        </Panel>

        <div
          ref={detail} tabIndex={-1} aria-label={t('inbox.selected')}
          className={cn('relative min-h-0 min-w-0 outline-none lg:scroll-pt-36 lg:scroll-pb-32 lg:overflow-y-auto', !(selected && wanted) && 'max-lg:hidden')}
        >
          {selected && (
            <Button variant="ghost" size="sm" className="mb-2 lg:hidden" onClick={() => setParams(filter === 'answered' ? { filter } : {}, { replace: true })}>
              <ArrowLeft aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('nav.inbox')}
            </Button>
          )}
          {selected?.card && (
            <div className="space-y-2" aria-live="polite">
              <Card
                key={selected.card.id} card={selected.card} busy={respond.isPending} shortcuts={!selected.card.payload.vote} assurance live ask
                actions={selected.card.payload.vote && selected.card.status === 'pending' ? <VotePanel card={selected.card} /> : undefined}
                onRespond={(response, option, note) => respond.mutate({ id: selected.card!.id, response, option, note })}
              />
              {errorFor?.id === selected.card.id && <ErrorNote error={errorFor.error} />}
              <div className="flex justify-end">
                <Link className="inline-flex h-8 items-center gap-1.5 text-sm text-muted hover:text-fg" to={`/extensyvs/${selected.card.extensyv_id}/room?d=${selected.card.decision_id}`}>
                  {t('inbox.readDeliberation')}<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />
                </Link>
              </div>
            </div>
          )}
          {selected?.checkin && <CheckinDetail key={selected.checkin.id} c={selected.checkin} />}
          {!selected && !loading && (
            <Panel className="flex h-full items-center justify-center">
              <EmptyState icon={InboxIcon} title={wanted ? t('inbox.gone') : t('inbox.select')}>
                {wanted ? t('inbox.goneBody') : t('inbox.selectBody')}
              </EmptyState>
            </Panel>
          )}
        </div>
      </div>
    </div>
  )
}
