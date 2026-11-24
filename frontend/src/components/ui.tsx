import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react'
import type { Tone } from '../lib/format'

export const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(' ')

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost' | 'warn'
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-indigo-600 text-white hover:bg-indigo-500 disabled:bg-indigo-300',
  secondary: 'bg-white text-slate-800 ring-1 ring-slate-300 hover:bg-slate-50 disabled:text-slate-400',
  danger: 'bg-red-600 text-white hover:bg-red-500 disabled:bg-red-300',
  warn: 'bg-amber-500 text-white hover:bg-amber-400 disabled:bg-amber-200',
  ghost: 'text-slate-600 hover:bg-slate-100 disabled:text-slate-300',
}

/** Button styling, also for links that should look like buttons (e.g. file downloads). */
export const buttonClass = (variant: Variant = 'secondary', size: 'sm' | 'md' | 'lg' = 'md', className?: string) => cn(
  'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500',
  size === 'sm' && 'px-2.5 py-1 text-xs',
  size === 'md' && 'px-3.5 py-2 text-sm',
  size === 'lg' && 'px-5 py-3 text-base',
  VARIANTS[variant],
  className,
)
export function Button({
  variant = 'secondary', size = 'md', className, ...p
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' | 'lg' }) {
  return <button {...p} className={buttonClass(variant, size, className)} />
}

const TONES: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-700 ring-slate-200',
  indigo: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  amber: 'bg-amber-50 text-amber-800 ring-amber-200',
  red: 'bg-red-50 text-red-700 ring-red-200',
  sky: 'bg-sky-50 text-sky-700 ring-sky-200',
  violet: 'bg-violet-50 text-violet-700 ring-violet-200',
}

export function Badge({ tone = 'slate', children, className, ...p }:
  { tone?: Tone; children: ReactNode; className?: string } & React.HTMLAttributes<HTMLSpanElement>) {
  return (
    <span {...p} className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset', TONES[tone], className)}>
      {children}
    </span>
  )
}

export function Panel({ title, action, children, className }:
  { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-xl bg-white shadow-sm ring-1 ring-slate-200', className)}>
      {(title || action) && (
        <header className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-slate-600">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-400">{hint}</span>}
    </label>
  )
}

const INPUT = 'w-full rounded-lg border-0 bg-white px-3 py-2 text-sm text-slate-900 ring-1 ring-slate-300 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 disabled:bg-slate-50 disabled:text-slate-500'
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cn(INPUT, p.className)} />
export const Textarea = (p: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea rows={3} {...p} className={cn(INPUT, p.className)} />
export const Select = (p: SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={cn(INPUT, p.className)} />

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const e = error as { message?: string; violations?: { reason: string }[] }
  return (
    <div role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 ring-1 ring-red-200">
      {e.message ?? String(error)}
      {e.violations && e.violations.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs">
          {e.violations.map((v, i) => <li key={i}>{v.reason}</li>)}
        </ul>
      )}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">{children}</div>
}

export function Avatar({ name, agent, className }: { name: string; agent?: boolean; className?: string }) {
  const initials = name.split(/\s+/).map((s) => s[0]).slice(0, 2).join('').toUpperCase()
  return (
    <span
      title={agent ? `${name}'s agent` : name}
      className={cn(
        'inline-flex h-7 w-7 shrink-0 items-center justify-center text-[11px] font-semibold',
        agent ? 'rounded-md bg-slate-800 text-slate-100' : 'rounded-full bg-indigo-100 text-indigo-700',
        className,
      )}
    >
      {agent ? '⚙' : initials}
    </span>
  )
}
