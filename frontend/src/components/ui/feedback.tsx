import { createContext, useCallback, useContext, useEffect, useRef, useState, type HTMLAttributes, type ReactNode } from 'react'
import { CircleAlert, CircleCheck, Ghost as GhostIcon, Info, LoaderCircle, RotateCcw, TriangleAlert, X, type LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { Tone } from '../../lib/format'
import { errorKind } from '../../lib/errors'
import { cn } from './cn'
import { Button } from './Button'
import { TONE_TEXT } from './Badge'

/* ---------------------------------------------------------------- notice */

const NOTICE_BG: Record<Tone, string> = {
  neutral: 'bg-subtle border-border', info: 'bg-info-subtle border-transparent', success: 'bg-success-subtle border-transparent',
  warning: 'bg-warning-subtle border-transparent', danger: 'bg-danger-subtle border-transparent', accent: 'bg-panel border-accent/50',
}
const NOTICE_ICON: Record<Tone, LucideIcon> = {
  neutral: Info, info: Info, success: CircleCheck, warning: TriangleAlert, danger: CircleAlert, accent: CircleAlert,
}

/** A status message on a soft tint. Pass role="status" or role="alert" when it appears in response to an action. */
export function Notice({ tone = 'neutral', icon = true, children, className, action, ...p }:
  { tone?: Tone; icon?: boolean; children: ReactNode; className?: string; action?: ReactNode } & HTMLAttributes<HTMLDivElement>) {
  const Icon = NOTICE_ICON[tone]
  return (
    <div {...p} className={cn('flex flex-wrap items-start gap-x-4 gap-y-2 rounded-lg border px-3 py-2.5 text-base text-fg', NOTICE_BG[tone], className)}>
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        {icon && <Icon aria-hidden className={cn('mt-0.5 h-4 w-4 shrink-0', TONE_TEXT[tone])} strokeWidth={1.5} />}
        <div className="min-w-0 flex-1">{children}</div>
      </div>
      {action && <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  )
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation()
  if (!error) return null
  const e = error as { message?: string; violations?: { reason: string }[] }
  return (
    <Notice tone="danger" role="alert" action={onRetry && <Button size="sm" onClick={onRetry}><RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('common.retry')}</Button>}>
      {e.message ?? String(error)}
      {e.violations && e.violations.length > 0 && (
        <ul className="mt-1 list-disc pl-4 text-sm">
          {e.violations.map((v, i) => <li key={i}>{v.reason}</li>)}
        </ul>
      )}
    </Notice>
  )
}

/* ---------------------------------------------------------------- loading */

/** True once `ms` have passed: loading states wait 200 ms so fast responses never flash a skeleton. */
export function useDelayed(ms = 200): boolean {
  const [shown, setShown] = useState(ms <= 0)
  useEffect(() => {
    if (ms <= 0) return
    const t = setTimeout(() => setShown(true), ms)
    return () => clearTimeout(t)
  }, [ms])
  return shown
}

export function Loading({ children, delay = 200 }: { children?: ReactNode; delay?: number }) {
  const { t } = useTranslation()
  const shown = useDelayed(delay)
  return (
    <p role="status" className={cn('flex items-center gap-2 py-3 text-sm text-muted', !shown && 'invisible')}>
      <LoaderCircle aria-hidden className="h-4 w-4 motion-safe:animate-spin" strokeWidth={1.5} />
      {children ?? t('common.loading')}
    </p>
  )
}

/** A placeholder bar. Wrap groups in <SkeletonGroup> so the whole block waits for the show delay. */
export function Skeleton({ className, style }: { className?: string; style?: React.CSSProperties }) {
  return <span aria-hidden style={style} className={cn('block rounded-sm bg-subtle motion-safe:animate-shimmer', className)} />
}

export function SkeletonGroup({ children, label, className, delay = 200 }: { children: ReactNode; label?: string; className?: string; delay?: number }) {
  const { t } = useTranslation()
  const shown = useDelayed(delay)
  return (
    <div role="status" aria-label={label ?? t('common.loading')} className={cn(!shown && 'invisible', className)}>
      {children}
    </div>
  )
}

/** Rows of a list: avatar or icon, a title line and a meta line. */
export function SkeletonList({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <SkeletonGroup className={className}>
      <ul className="divide-y divide-border">
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} className="flex items-center gap-3 px-3 py-3">
            <Skeleton className="h-6 w-6 rounded-full" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-3" style={{ width: `${55 - i * 7}%` }} />
              <Skeleton className="h-2.5 w-1/4" />
            </div>
            <Skeleton className="h-6 w-20 rounded-md" />
          </li>
        ))}
      </ul>
    </SkeletonGroup>
  )
}

/* ---------------------------------------------------------------- empty & error states */

/** No data: an icon, one sentence, and the primary next step. `ghost` swaps the icon for Extensyv's ghost, which
 *  bobs gently (and holds still under prefers-reduced-motion). Use it where nothing is wrong and nothing is due. */
export function EmptyState({ icon, ghost, title, children, action, className, compact }: {
  icon?: LucideIcon; ghost?: boolean; title: ReactNode; children?: ReactNode; action?: ReactNode; className?: string; compact?: boolean
}) {
  const Icon = ghost ? GhostIcon : icon ?? Info
  return (
    <div className={cn('flex flex-col items-center px-6 text-center', compact ? 'py-8' : 'py-14', className)}>
      <span className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-panel text-muted shadow-panel">
        <Icon aria-hidden data-ghost={ghost ? '' : undefined} className={cn('h-4 w-4', ghost && 'motion-safe:animate-float')} strokeWidth={1.5} />
      </span>
      <p className="text-base font-medium text-fg">{title}</p>
      {children && <div className="mt-1 max-w-[52ch] text-sm text-muted">{children}</div>}
      {action && <div className="mt-4 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  )
}

/** One quiet line in Extensyv's own voice: where you are, and what happens next. It says nothing the
 *  interface cannot back up; it only says it in a way a person reads once and remembers. */
export function Ghost({ children, className }: { children?: ReactNode; className?: string }) {
  return (
    <p className={cn('flex items-center gap-2 text-sm text-faint', className)}>
      <GhostIcon aria-hidden className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />
      <span className="min-w-0">{children}</span>
    </p>
  )
}

/** A failed load: what happened (the real message, always) and the way out. The line under it depends on the
 *  kind of failure, so a dead network, a missing page and a server fault do not all read the same. */
export function ErrorState({ error, onRetry, title, className }: {
  error: unknown; onRetry?: () => void; title?: ReactNode; className?: string
}) {
  const { t } = useTranslation()
  const message = (error as { message?: string })?.message ?? String(error)
  const kind = errorKind(error)
  return (
    <div role="alert" className={cn('flex flex-col items-center px-6 py-12 text-center', className)}>
      <span className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-danger-subtle text-danger">
        <CircleAlert aria-hidden className="h-4 w-4" strokeWidth={1.5} />
      </span>
      <p className="text-base font-medium text-fg">{title ?? t('common.didNotLoad')}</p>
      <p className="mt-1 max-w-[52ch] text-sm text-muted">{message}</p>
      <p className="mt-1 max-w-[52ch] text-sm text-faint">{kind === 'other' ? t('common.didNotLoadHint') : t(`common.errorHint.${kind}`)}</p>
      {onRetry && <Button className="mt-4" size="sm" onClick={onRetry}><RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('common.tryAgain')}</Button>}
    </div>
  )
}

/* ---------------------------------------------------------------- toast */

export type ToastTone = 'neutral' | 'success' | 'danger'
interface ToastItem { id: number; message: ReactNode; tone: ToastTone }
const ToastContext = createContext<(message: ReactNode, tone?: ToastTone) => void>(() => {})
export const useToast = () => useContext(ToastContext)

/** Short confirmations after an action, announced politely; they dismiss themselves after six seconds. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const [items, setItems] = useState<ToastItem[]>([])
  const next = useRef(1)
  const dismiss = useCallback((id: number) => setItems((xs) => xs.filter((x) => x.id !== id)), [])
  const push = useCallback((message: ReactNode, tone: ToastTone = 'neutral') => {
    const id = next.current++
    setItems((xs) => [...xs.slice(-2), { id, message, tone }])
    setTimeout(() => dismiss(id), 6000)
  }, [dismiss])
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div aria-live="polite" role="status" className="pointer-events-none fixed inset-x-3 bottom-3 z-[60] flex flex-col items-end gap-2 sm:left-auto sm:w-96">
        {items.map((x) => {
          const Icon = x.tone === 'success' ? CircleCheck : x.tone === 'danger' ? CircleAlert : Info
          return (
            <div key={x.id} className="pointer-events-auto flex w-full items-start gap-2.5 rounded-lg border border-border bg-raised py-2 pr-1.5 pl-3 text-base text-fg shadow-pop animate-fade-in">
              <Icon aria-hidden className={cn('mt-0.5 h-4 w-4 shrink-0', x.tone === 'success' ? 'text-success' : x.tone === 'danger' ? 'text-danger' : 'text-muted')} strokeWidth={1.5} />
              <span className="min-w-0 flex-1">{x.message}</span>
              <button type="button" aria-label={t('common.dismiss')} onClick={() => dismiss(x.id)}
                className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg">
                <X aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}
