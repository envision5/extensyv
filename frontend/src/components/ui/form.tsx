import {
  cloneElement, forwardRef, isValidElement, useId, type InputHTMLAttributes, type ReactElement, type ReactNode,
  type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from 'react'
import * as SwitchPrimitive from '@radix-ui/react-switch'
import { ChevronDown } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from './cn'

// 16px on small screens (no iOS zoom), 14px from sm up
const CONTROL = cn(
  'block w-full rounded-md border border-border-strong bg-panel px-2.5 text-md text-fg shadow-panel transition-colors sm:text-base',
  'hover:border-faint focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/25',
  'disabled:cursor-not-allowed disabled:bg-subtle disabled:text-muted',
  'aria-[invalid=true]:border-danger',
)

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input(p, ref) {
  return <input ref={ref} {...p} className={cn(CONTROL, 'h-8 pointer-coarse:h-11', p.className)} />
})

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea(p, ref) {
  return <textarea ref={ref} rows={3} {...p} className={cn(CONTROL, 'py-1.5 leading-relaxed', p.className)} />
})

/** A native select (keyboard, mobile pickers and form semantics for free), styled to match. */
export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(function Select({ className, ...p }, ref) {
  return (
    <span className={cn('relative block', className)}>
      <select ref={ref} {...p} className={cn(CONTROL, 'h-8 appearance-none pr-8 pointer-coarse:h-11')} />
      <ChevronDown aria-hidden strokeWidth={1.5} className="pointer-events-none absolute top-1/2 right-2 h-4 w-4 -translate-y-1/2 text-muted" />
    </span>
  )
})

/** Label above, helper text below, wired to the control with id / aria-describedby. */
export function Field({ label, hint, children, className, optional }: {
  label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string; optional?: boolean
}) {
  const { t } = useTranslation()
  const id = useId()
  const hintId = `${id}-hint`
  const labelText = (
    <>
      {label}
      {optional && <span className="ml-1 font-normal text-faint">{t('common.optional')}</span>}
    </>
  )
  if (!isValidElement(children)) {
    return (
      <label className={cn('block', className)}>
        <span className="mb-1.5 block text-sm font-medium text-fg">{labelText}</span>
        {children}
        {hint && <span className="mt-1.5 block text-sm text-muted">{hint}</span>}
      </label>
    )
  }
  const child = children as ReactElement<{ id?: string; 'aria-describedby'?: string }>
  const controlId = child.props.id ?? id
  return (
    <div className={className}>
      <label htmlFor={controlId} className="mb-1.5 block text-sm font-medium text-fg">{labelText}</label>
      {cloneElement(child, { id: controlId, 'aria-describedby': hint ? hintId : child.props['aria-describedby'] })}
      {hint && <p id={hintId} className="mt-1.5 text-sm text-muted">{hint}</p>}
    </div>
  )
}

export function Checkbox({ label, description, className, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode; description?: ReactNode }) {
  return (
    <label className={cn('flex min-h-8 cursor-pointer items-start gap-2.5 py-1 text-base text-fg pointer-coarse:min-h-11', p.disabled && 'cursor-not-allowed text-muted', className)}>
      <input type="checkbox" {...p} className="mt-0.5 h-4 w-4 shrink-0 rounded-sm accent-accent" />
      <span className="min-w-0">
        {label}
        {description && <span className="block text-sm text-muted">{description}</span>}
      </span>
    </label>
  )
}

export function Switch({ checked, onCheckedChange, label, description, disabled, id, ...p }: {
  checked: boolean; onCheckedChange: (v: boolean) => void; label: ReactNode; description?: ReactNode; disabled?: boolean; id?: string
  'data-testid'?: string
}) {
  const auto = useId()
  const sid = id ?? auto
  return (
    <div className="flex items-start justify-between gap-4 py-1">
      <label htmlFor={sid} className="min-w-0 cursor-pointer">
        <span className="block text-base text-fg">{label}</span>
        {description && <span className="block text-sm text-muted">{description}</span>}
      </label>
      <SwitchPrimitive.Root
        id={sid} checked={checked} onCheckedChange={onCheckedChange} disabled={disabled} {...p}
        className="relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full border border-border-strong bg-subtle transition-colors data-[state=checked]:border-accent data-[state=checked]:bg-accent disabled:opacity-50"
      >
        <SwitchPrimitive.Thumb className="block h-4 w-4 translate-x-0.5 rounded-full bg-panel shadow-panel transition-transform data-[state=checked]:translate-x-4" />
      </SwitchPrimitive.Root>
    </div>
  )
}
