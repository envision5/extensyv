import {
  cloneElement, createContext, isValidElement, useCallback, useContext, useEffect, useId, useRef, useState,
  type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactElement, type ReactNode,
  type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from 'react'
import { Link, NavLink } from 'react-router-dom'
import { ArrowLeft, CircleAlert, CircleCheck, Info, LoaderCircle, TriangleAlert, X } from 'lucide-react'
import type { Tone } from '../lib/format'

export const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(' ')

/* ---------------------------------------------------------------- buttons */

export type Variant = 'primary' | 'secondary' | 'quiet' | 'danger' | 'approve'
export type Size = 'sm' | 'md' | 'lg'

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-accent text-on-accent hover:bg-accent-hover disabled:opacity-50 disabled:hover:bg-accent',
  approve: 'bg-approve text-on-approve hover:opacity-90 disabled:opacity-50 disabled:hover:opacity-50',
  secondary: 'border border-line bg-surface text-ink hover:bg-sunken disabled:border-rule disabled:text-muted disabled:hover:bg-surface',
  quiet: 'text-ink hover:bg-sunken disabled:text-muted disabled:hover:bg-transparent',
  danger: 'border border-accent bg-surface text-accent hover:bg-accent-soft disabled:opacity-50',
}
const SIZES: Record<Size, string> = {
  // every size keeps a 44px tap target; sizes differ in weight, not in reach
  sm: 'min-h-11 px-2 text-caption',
  md: 'min-h-11 px-4 text-body',
  lg: 'min-h-12 px-6 text-body',
}

/** Button styling, also for links that should look like buttons (navigation, file downloads). */
export const buttonClass = (variant: Variant = 'secondary', size: Size = 'md', className?: string) => cn(
  'inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium transition-colors',
  SIZES[size], VARIANTS[variant], className,
)

export function Button({
  variant = 'secondary', size = 'md', className, type = 'button', ...p
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }) {
  return <button type={type} {...p} className={buttonClass(variant, size, className)} />
}

/** A square 44px button whose only content is an icon: it must carry an aria-label. */
export function IconButton({ className, type = 'button', ...p }:
  ButtonHTMLAttributes<HTMLButtonElement> & { 'aria-label': string }) {
  return (
    <button
      type={type} {...p}
      className={cn('inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-sunken hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent', className)}
    />
  )
}

/* ---------------------------------------------------------------- form controls */

const CONTROL = 'block w-full min-h-11 rounded-md border border-line bg-surface px-4 py-2 text-body text-ink transition-colors disabled:border-rule disabled:bg-sunken disabled:text-muted'
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cn(CONTROL, p.className)} />
export const Textarea = (p: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea rows={3} {...p} className={cn(CONTROL, 'leading-relaxed', p.className)} />
export const Select = (p: SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={cn(CONTROL, 'pr-8', p.className)} />

/** Label above, helper text below, wired to the control with id / aria-describedby. */
export function Field({ label, hint, children, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  const id = useId()
  const hintId = `${id}-hint`
  if (!isValidElement(children)) {
    return (
      <label className={cn('block', className)}>
        <span className="mb-1 block text-caption font-semibold text-ink">{label}</span>
        {children}
        {hint && <span className="mt-1 block text-caption text-muted">{hint}</span>}
      </label>
    )
  }
  const child = children as ReactElement<{ id?: string; 'aria-describedby'?: string }>
  const controlId = child.props.id ?? id
  return (
    <div className={className}>
      <label htmlFor={controlId} className="mb-1 block text-caption font-semibold text-ink">{label}</label>
      {cloneElement(child, { id: controlId, 'aria-describedby': hint ? hintId : child.props['aria-describedby'] })}
      {hint && <p id={hintId} className="mt-1 text-caption text-muted">{hint}</p>}
    </div>
  )
}

export function Checkbox({ label, className, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode }) {
  return (
    <label className={cn('flex min-h-11 cursor-pointer items-center gap-2 text-body text-ink', p.disabled && 'cursor-not-allowed text-muted', className)}>
      <input type="checkbox" {...p} className="h-4 w-4 shrink-0 accent-accent" />
      {label}
    </label>
  )
}

/* ---------------------------------------------------------------- type & structure */

const TONE_TEXT: Record<Tone, string> = {
  neutral: 'text-muted', ink: 'text-ink', accent: 'text-accent', approve: 'text-approve', warn: 'text-warn-ink',
}
const TONE_DOT: Record<Tone, string> = {
  neutral: 'bg-line', ink: 'bg-ink', accent: 'bg-accent', approve: 'bg-approve', warn: 'bg-warn',
}

/** A status label: a dot and small caps in the tone's color. No pill, no fill. */
export function Badge({ tone = 'neutral', children, className, dot = true, ...p }:
  { tone?: Tone; children: ReactNode; className?: string; dot?: boolean } & HTMLAttributes<HTMLSpanElement>) {
  return (
    <span {...p} className={cn('inline-flex items-center gap-2 whitespace-nowrap text-micro font-semibold uppercase tracking-[0.06em]', TONE_TEXT[tone], className)}>
      {dot && <span aria-hidden className={cn('h-2 w-2 shrink-0 rounded-full', TONE_DOT[tone])} />}
      {children}
    </span>
  )
}

/** Small caps label above a block. */
export const Eyebrow = ({ children, className }: { children: ReactNode; className?: string }) => (
  <p className={cn('text-micro font-semibold uppercase tracking-[0.06em] text-muted', className)}>{children}</p>
)

export const Rule = ({ className, strong }: { className?: string; strong?: boolean }) => (
  <hr className={cn('border-0 border-t', strong ? 'border-ink' : 'border-rule', className)} />
)

/** A titled block separated from the one above by a hairline rule. */
export function Section({ title, description, action, children, className, ...p }:
  { title?: ReactNode; description?: ReactNode; action?: ReactNode; children: ReactNode; className?: string } & Omit<HTMLAttributes<HTMLElement>, 'title'>) {
  const id = useId()
  return (
    <section {...p} aria-labelledby={title ? id : undefined} className={cn('border-t border-rule pt-6 first:border-t-0 first:pt-0', className)}>
      {(title || action) && (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            {title && <h2 id={id} className="text-heading font-semibold text-ink">{title}</h2>}
            {description && <p className="mt-1 max-w-[68ch] text-caption text-muted">{description}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  )
}

export function PageHeader({ eyebrow, back, title, titleTestId, lead, actions, children }: {
  eyebrow?: ReactNode; back?: ReactNode; title: ReactNode; titleTestId?: string; lead?: ReactNode; actions?: ReactNode; children?: ReactNode
}) {
  return (
    <header className="mb-8 border-b border-ink pb-6">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div className="min-w-0 max-w-[68ch]">
          {eyebrow && <div className="mb-2">{typeof eyebrow === 'string' ? <Eyebrow>{eyebrow}</Eyebrow> : eyebrow}</div>}
          <h1 className="font-serif text-display font-medium text-ink" data-testid={titleTestId}>{title}</h1>
          {lead && <p className="mt-2 text-lead text-muted">{lead}</p>}
          {children}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  )
}

export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="-ml-1 mb-2 inline-flex min-h-11 items-center gap-2 px-1 text-caption text-muted hover:text-ink">
      <ArrowLeft aria-hidden className="h-4 w-4" strokeWidth={1.75} />
      <span className="truncate">{children}</span>
    </Link>
  )
}

/** The typographic logo: "Meenoe" in Newsreader over a short oxblood rule. */
export function Wordmark({ size = 'md' }: { size?: 'md' | 'lg' }) {
  return (
    <span className={cn('relative inline-block pb-2 font-serif font-medium leading-none tracking-[-0.015em] text-ink', size === 'lg' ? 'text-display' : 'text-title')}>
      Meenoe
      <span aria-hidden className={cn('absolute bottom-0 left-0 h-[2px] bg-accent', size === 'lg' ? 'w-8' : 'w-6')} />
    </span>
  )
}

export function Avatar({ name, agent, size = 'md', className }: { name: string; agent?: boolean; size?: 'sm' | 'md'; className?: string }) {
  const initials = name.split(/\s+/).filter(Boolean).map((s) => s[0]).slice(0, 2).join('').toUpperCase()
  return (
    <span
      title={agent ? `${name}'s agent` : name}
      aria-hidden
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center font-semibold tracking-[0.02em]',
        size === 'sm' ? 'h-6 w-6 text-[10px]' : 'h-8 w-8 text-micro',
        agent ? 'rounded-md bg-ink text-paper' : 'rounded-full border border-rule bg-surface text-ink',
        className,
      )}
    >
      {initials}
    </span>
  )
}

/* ---------------------------------------------------------------- feedback */

const NOTICE: Record<Tone, string> = {
  neutral: 'bg-sunken', ink: 'bg-sunken', accent: 'bg-accent-soft', approve: 'bg-approve-soft', warn: 'bg-warn-soft',
}
const NOTICE_ICON = { neutral: Info, ink: Info, accent: CircleAlert, approve: CircleCheck, warn: TriangleAlert }

/** A status message on a soft wash. Pass role="status" or role="alert" when it appears in response to an action. */
export function Notice({ tone = 'neutral', icon = true, children, className, action, ...p }:
  { tone?: Tone; icon?: boolean; children: ReactNode; className?: string; action?: ReactNode } & HTMLAttributes<HTMLDivElement>) {
  const Icon = NOTICE_ICON[tone]
  return (
    <div {...p} className={cn('flex flex-wrap items-start gap-x-4 gap-y-2 rounded-md px-4 py-2 text-body text-ink', NOTICE[tone], className)}>
      <div className="flex min-w-0 flex-1 items-start gap-2 py-1">
        {icon && <Icon aria-hidden className={cn('mt-1 h-4 w-4 shrink-0', TONE_TEXT[tone])} strokeWidth={1.75} />}
        <div className="min-w-0 flex-1">{children}</div>
      </div>
      {action}
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const e = error as { message?: string; violations?: { reason: string }[] }
  return (
    <Notice tone="accent" role="alert">
      {e.message ?? String(error)}
      {e.violations && e.violations.length > 0 && (
        <ul className="mt-1 list-disc pl-4 text-caption">
          {e.violations.map((v, i) => <li key={i}>{v.reason}</li>)}
        </ul>
      )}
    </Notice>
  )
}

export function EmptyState({ title, children, action, className }: { title: ReactNode; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn('border-y border-rule py-12', className)}>
      <p className="font-serif text-title text-ink">{title}</p>
      {children && <div className="mt-2 max-w-[60ch] text-body text-muted">{children}</div>}
      {action && <div className="mt-6">{action}</div>}
    </div>
  )
}

export function Loading({ children = 'Loading…' }: { children?: ReactNode }) {
  return (
    <p role="status" className="flex items-center gap-2 py-4 text-caption text-muted">
      <LoaderCircle aria-hidden className="h-4 w-4 motion-safe:animate-spin" strokeWidth={1.75} />
      {children}
    </p>
  )
}

/* ---------------------------------------------------------------- tables */

export const TABLE = 'w-full border-collapse text-body'
export const THEAD = 'border-b border-ink text-left'
export const TH = 'pb-2 pr-4 align-bottom text-micro font-semibold uppercase tracking-[0.06em] text-muted'
export const TBODY = 'divide-y divide-rule'
export const TD = 'py-2 pr-4 align-top'

/* ---------------------------------------------------------------- tabs */

export function Tabs({ label, items }: { label: string; items: { to: string; label: string; testid?: string }[] }) {
  return (
    <nav aria-label={label} className="-mx-4 overflow-x-auto px-4">
      <ul className="flex min-w-max gap-6 border-b border-rule">
        {items.map((t) => (
          <li key={t.to}>
            <NavLink
              to={t.to} data-testid={t.testid}
              className={({ isActive }) => cn(
                '-mb-px inline-flex min-h-11 items-center border-b-2 text-body transition-colors',
                isActive ? 'border-accent font-semibold text-ink' : 'border-transparent text-muted hover:text-ink',
              )}
            >
              {t.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/* ---------------------------------------------------------------- dialog */

/** A native modal dialog: the browser traps focus, Escape closes it, focus returns to the opener. */
export function Dialog({ open, onClose, title, children, footer }:
  { open: boolean; onClose: () => void; title: ReactNode; children?: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) {
      if (typeof d.showModal === 'function') d.showModal()
      else d.setAttribute('open', '')
    } else if (!open && d.open) {
      if (typeof d.close === 'function') d.close()
      else d.removeAttribute('open')
    }
  }, [open])
  return (
    <dialog
      ref={ref} aria-labelledby={id} onClose={onClose}
      className="m-auto w-[min(32rem,calc(100vw-32px))] rounded-lg border border-rule bg-surface p-0 text-ink shadow-pop"
    >
      {open && (
        <>
          <div className="px-6 pt-6 pb-4">
            <h2 id={id} className="text-heading font-semibold">{title}</h2>
            {children && <div className="mt-2 text-body text-muted">{children}</div>}
          </div>
          {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-rule px-6 py-4">{footer}</div>}
        </>
      )}
    </dialog>
  )
}

/** A button that asks before it acts. Replaces window.confirm with a keyboard-friendly dialog. */
export function ConfirmButton({ title, body, confirmLabel, onConfirm, children, variant = 'secondary', size = 'md', disabled, ...p }: {
  title: ReactNode; body?: ReactNode; confirmLabel: string; onConfirm: () => void; children: ReactNode
  variant?: Variant; size?: Size; disabled?: boolean; 'data-testid'?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button {...p} variant={variant} size={size} disabled={disabled} onClick={() => setOpen(true)}>{children}</Button>
      <Dialog
        open={open} onClose={() => setOpen(false)} title={title}
        footer={
          <>
            <Button variant="quiet" onClick={() => setOpen(false)} autoFocus>Cancel</Button>
            <Button variant={variant === 'danger' ? 'danger' : 'primary'} onClick={() => { setOpen(false); onConfirm() }}>{confirmLabel}</Button>
          </>
        }
      >
        {body}
      </Dialog>
    </>
  )
}

/* ---------------------------------------------------------------- toast */

type ToastTone = 'neutral' | 'approve' | 'accent'
interface ToastItem { id: number; message: ReactNode; tone: ToastTone }
const ToastContext = createContext<(message: ReactNode, tone?: ToastTone) => void>(() => {})
export const useToast = () => useContext(ToastContext)

/** Short confirmations after an action, announced politely; they dismiss themselves after six seconds. */
export function ToastProvider({ children }: { children: ReactNode }) {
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
      <div aria-live="polite" role="status" className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-end gap-2 sm:left-auto">
        {items.map((t) => {
          const Icon = t.tone === 'approve' ? CircleCheck : t.tone === 'accent' ? CircleAlert : Info
          return (
            <div key={t.id} className="pointer-events-auto flex w-full max-w-sm items-center gap-2 rounded-lg bg-ink py-1 pr-1 pl-4 text-body text-paper shadow-pop sm:w-auto">
              <Icon aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.75} />
              <span className="min-w-0 flex-1 py-2">{t.message}</span>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)}
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-md opacity-80 hover:opacity-100">
                <X aria-hidden className="h-4 w-4" />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}
