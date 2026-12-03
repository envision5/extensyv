import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowUp, Eraser, MessagesSquare, X } from 'lucide-react'
import { api } from '../api/client'
import type { CardAsk, CardView, ClerkMessage } from '../types'
import { blocks, suggestions } from '../lib/inquiry'
import { Button, ErrorNote, IconButton, Skeleton, Textarea, cn } from './ui'

const EMPTY: CardAsk = { card_id: '', messages: [], turn_count: 0, max_turns: 40 }

/** The height of what the conversation scrolls in: the nearest scrolling ancestor, else the window. */
function viewportOf(el: HTMLElement): number {
  for (let p = el.parentElement; p; p = p.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(p).overflowY) && p.clientHeight > 0) return p.clientHeight
  }
  return window.innerHeight
}

/** A clerk's answer: prose with citations, and what it read to get there. */
function Turn({ m, last }: { m: ClerkMessage; last: boolean }) {
  const { t } = useTranslation()
  const parts = useMemo(() => blocks(m.text), [m.text])
  return (
    <div data-testid="clerk-turn" data-last={last ? 'true' : undefined} className="max-w-[68ch]">
      <p className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.09em] text-muted uppercase">
        <MessagesSquare aria-hidden className="h-3.5 w-3.5" strokeWidth={1.75} />{t('inquiry.clerk')}
      </p>
      <div className="space-y-2 text-base leading-6 text-fg">
        {parts.map((b, i) => b.kind === 'h' ? (
          <h4 key={i} className="pt-1 text-[13px] font-semibold text-fg">{b.parts.map((p, j) => <Span key={j} p={p} />)}</h4>
        ) : b.kind === 'li' ? (
          <ul key={i} className="list-disc pl-5"><li>{b.parts.map((p, j) => <Span key={j} p={p} />)}</li></ul>
        ) : (
          <p key={i}>{b.parts.map((p, j) => <Span key={j} p={p} />)}</p>
        ))}
      </div>
      {(m.read?.length ?? 0) > 0 && (
        <p className="mt-2 text-xs text-faint" data-testid="clerk-read">
          {t('inquiry.read')}{' '}
          {m.read!.map((r, i) => (
            <span key={`${r.tool}-${i}`} title={r.summary} className={cn(r.error && 'text-warning')}>
              {i > 0 && <span aria-hidden> · </span>}{r.tool}{r.summary && r.summary !== 'read' ? ` (${r.summary})` : ''}
            </span>
          ))}
        </p>
      )}
      {(m.citations?.length ?? 0) > 0 && (
        <p className="mt-1.5 flex flex-wrap items-center gap-1" data-testid="clerk-citations">
          <span className="text-xs text-faint">{t('inquiry.from')}</span>
          {m.citations!.map((c) => (
            <span key={c} className="rounded-sm border border-border px-1.5 py-px text-[11px] text-muted">{c}</span>
          ))}
        </p>
      )}
    </div>
  )
}

function Span({ p }: { p: ReturnType<typeof blocks>[number]['parts'][number] }) {
  if ('ref' in p) return <span className="rounded-sm bg-subtle px-1 py-px text-[0.92em] text-muted">{p.text}</span>
  if ('bold' in p) return <strong className="font-semibold text-fg">{p.text}</strong>
  return <>{p.text}</>
}

/** "Reading the record… 4s": a wait that says what it is doing, and for how long. */
function Working() {
  const { t } = useTranslation()
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const id = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(id)
  }, [])
  return (
    <p role="status" aria-live="polite" data-testid="clerk-working" className="flex items-center gap-2 text-sm text-muted">
      <span aria-hidden className="flex gap-0.5">
        {[0, 1, 2].map((i) => (
          <span key={i} className="h-1.5 w-1.5 rounded-full bg-muted motion-safe:animate-pulse"
            style={{ animationDelay: `${i * 160}ms` }} />
        ))}
      </span>
      {seconds > 0 ? t('inquiry.thinkingFor', { s: seconds }) : t('inquiry.thinking')}
    </p>
  )
}

/**
 * Ask about this card. The clerk reads the record - the card, the deliberation, the ledger, the documents - and
 * answers questions about it. It cannot approve, object or take over: the decision stays with the person.
 */
export default function AskClerk({ card, open, onClose }: { card: CardView; open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [draft, setDraft] = useState('')
  const [sent, setSent] = useState('')  // the question in flight, shown before the answer arrives
  const field = useRef<HTMLTextAreaElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const key = ['card-ask', card.id]

  const conversation = useQuery({ queryKey: key, queryFn: () => api.cardAsk(card.id), enabled: open, staleTime: 30_000 })
  const data = conversation.data ?? EMPTY
  const asks = useMemo(() => suggestions(card, t), [card, t])

  const ask = useMutation({
    mutationFn: (message: string) => api.askClerk(card.id, message),
    onSuccess: (next) => { qc.setQueryData(key, next); setSent('') },
    onError: (_error, message) => { setSent(''); setDraft(message) },  // give the question back
  })
  const clear = useMutation({
    mutationFn: () => api.clearAsk(card.id),
    onSuccess: (next) => qc.setQueryData(key, next),
  })

  useEffect(() => {
    if (open) field.current?.focus()
  }, [open])
  // follow the conversation: the wait while it reads, then the question the newest answer belongs to, so the answer
  // is read from its first line (it may be taller than the panel)
  useEffect(() => {
    if (!open) return
    const box = list.current
    if (!box) return
    if (ask.isPending) {
      box.querySelector('[data-testid="clerk-working"]')?.scrollIntoView?.({ block: 'nearest' })
      return
    }
    const last = box.querySelector('[data-last="true"]')
    const questions = box.querySelectorAll('[data-testid="clerk-question"]')
    const question = questions.length ? questions[questions.length - 1] : null
    // a long answer is read from its first line: pin the question it answers to the top of the pane, and the answer
    // starts right below it. A short one is simply brought into view.
    const tall = last ? last.getBoundingClientRect().height > viewportOf(box) * 0.7 : false
    if (tall && question) question.scrollIntoView?.({ block: 'start' })
    else (last ?? question)?.scrollIntoView?.({ block: 'nearest' })
  }, [open, data.messages.length, ask.isPending])

  const send = (text: string) => {
    const message = text.trim()
    if (!message || ask.isPending) return
    setSent(message)
    setDraft('')
    ask.mutate(message)
  }
  const left = Math.max(0, data.max_turns - data.turn_count)
  const busy = ask.isPending

  if (!open) return null
  return (
    <section data-testid="ask-clerk" aria-label={t('inquiry.title')} className="rounded-b-lg border-t border-border bg-panel px-5 pt-4 @xl:px-6">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="flex items-center gap-1.5 text-sm font-semibold text-fg">
            <MessagesSquare aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('inquiry.title')}
          </h4>
          <p className="mt-0.5 text-sm text-muted">{t('inquiry.lead')}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {data.messages.length > 0 && (
            <Button size="sm" variant="ghost" loading={clear.isPending} data-testid="clerk-clear"
              onClick={() => clear.mutate()} title={t('inquiry.private')}>
              <Eraser aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{t('inquiry.clear')}
            </Button>
          )}
          <IconButton aria-label={t('inquiry.close')} onClick={onClose} data-testid="clerk-close">
            <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
          </IconButton>
        </div>
      </div>

      {conversation.isPending && (
        <div className="mt-4 space-y-2"><Skeleton className="h-3 w-1/2" /><Skeleton className="h-3 w-2/3" /></div>
      )}
      {conversation.error && <div className="mt-3"><ErrorNote error={conversation.error} onRetry={() => conversation.refetch()} /></div>}

      {/* no scroll box of its own: the conversation grows and the pane around the card scrolls, so there is one
          scrollbar to reach it by. The composer below stays pinned to the bottom of that pane. */}
      <div ref={list} className="mt-3 space-y-4" aria-live="polite">
        {!conversation.isPending && data.messages.length === 0 && !sent && (
          <p className="text-sm text-muted">{t('inquiry.empty')}</p>
        )}
        {data.messages.map((m, i) => m.role === 'you' ? (
          <div key={`you-${i}`} data-testid="clerk-question" className="flex justify-end">
            <div className="max-w-[52ch] rounded-md bg-selected px-3 py-2 text-base text-fg">
              <span className="sr-only">{t('inquiry.you')}: </span>{m.text}
            </div>
          </div>
        ) : (
          <Turn key={`clerk-${i}`} m={m} last={i === data.messages.length - 1} />
        ))}
        {sent && busy && (
          <div className="flex justify-end"><div className="max-w-[52ch] rounded-md bg-selected px-3 py-2 text-base text-fg">{sent}</div></div>
        )}
        {busy && <Working />}
      </div>

      {ask.error && <div className="mt-3"><ErrorNote error={ask.error} /></div>}

      {data.messages.length === 0 && !busy && (
        <div className="mt-3" data-testid="clerk-suggestions">
          <p className="text-xs text-faint">{t('inquiry.suggested')}</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {asks.map((q) => (
              <button key={q} type="button" onClick={() => send(q)} data-testid="clerk-suggestion"
                className="rounded-full border border-border-strong bg-panel px-2.5 py-1 text-sm text-fg transition-colors hover:bg-hover">
                {q}
              </button>
            ))}
          </div>
        </div>
      )}

      <form className="sticky bottom-0 z-10 mt-1 bg-panel pt-2 pb-4" onSubmit={(e) => { e.preventDefault(); send(draft) }}>
        <label htmlFor={`ask-${card.id}`} className="sr-only">{t('inquiry.placeholder')}</label>
        <div className="flex items-end gap-2">
          <Textarea
            id={`ask-${card.id}`} ref={field} rows={2} value={draft} data-testid="clerk-input"
            placeholder={t('inquiry.placeholder')} disabled={busy || left === 0}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(draft) }
              if (e.key === 'Escape') { e.preventDefault(); onClose() }
            }}
          />
          <Button type="submit" variant="primary" disabled={!draft.trim() || busy || left === 0} loading={busy} data-testid="clerk-send">
            <ArrowUp aria-hidden className="h-4 w-4" strokeWidth={2} />{t('inquiry.send')}
          </Button>
        </div>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-faint">
          <span>{t('inquiry.hint')}</span>
          <span aria-hidden>·</span>
          <span data-testid="clerk-left">{left === 0 ? t('inquiry.full') : t('inquiry.left', { n: left, max: data.max_turns })}</span>
        </p>
      </form>
    </section>
  )
}
