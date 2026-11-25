import { forwardRef, type AnchorHTMLAttributes, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Link, type LinkProps } from 'react-router-dom'
import { LoaderCircle } from 'lucide-react'
import { cn } from './cn'

export type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'quiet'
export type Size = 'sm' | 'md' | 'lg'

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-accent text-on-accent shadow-panel hover:bg-accent-hover disabled:opacity-50 disabled:hover:bg-accent',
  secondary: 'border border-border-strong bg-panel text-fg shadow-panel hover:bg-hover disabled:text-faint disabled:hover:bg-panel',
  ghost: 'text-fg hover:bg-hover disabled:text-faint disabled:hover:bg-transparent',
  quiet: 'text-fg hover:bg-hover disabled:text-faint disabled:hover:bg-transparent',
  danger: 'border border-border-strong bg-panel text-danger hover:border-danger hover:bg-danger-subtle disabled:opacity-50',
}
// 28 / 32 / 40px on desktop; every size grows to a 44px target on touch screens
const SIZES: Record<Size, string> = {
  sm: 'h-7 px-2 text-sm gap-1.5 pointer-coarse:min-h-11',
  md: 'h-8 px-3 text-base gap-2 pointer-coarse:min-h-11',
  lg: 'h-10 px-4 text-base gap-2 pointer-coarse:min-h-11',
}
const ICON_SIZES: Record<Size, string> = {
  sm: 'h-7 w-7 pointer-coarse:h-11 pointer-coarse:w-11',
  md: 'h-8 w-8 pointer-coarse:h-11 pointer-coarse:w-11',
  lg: 'h-10 w-10 pointer-coarse:h-11 pointer-coarse:w-11',
}

const BASE = 'inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-md font-medium transition-colors'

/** Button styling, also for links that should look like buttons (navigation, downloads). */
export const buttonClass = (variant: Variant = 'secondary', size: Size = 'md', className?: string) =>
  cn(BASE, SIZES[size], VARIANTS[variant], className)

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: Size
  /** Shows a spinner, keeps the label, blocks clicks. */
  loading?: boolean
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', className, type = 'button', loading, disabled, children, ...p }, ref,
) {
  return (
    <button
      ref={ref} type={type} {...p} disabled={disabled || loading} aria-busy={loading || undefined}
      className={buttonClass(variant, size, className)}
    >
      {loading && <LoaderCircle aria-hidden className="h-4 w-4 shrink-0 motion-safe:animate-spin" strokeWidth={1.5} />}
      {children}
    </button>
  )
})

/** A square button whose only content is an icon: it must carry an aria-label. */
export const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  'aria-label': string; size?: Size; variant?: 'ghost' | 'secondary'
}>(function IconButton({ className, type = 'button', size = 'md', variant = 'ghost', ...p }, ref) {
  return (
    <button
      ref={ref} type={type} {...p}
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-hover hover:text-fg disabled:opacity-40 disabled:hover:bg-transparent',
        variant === 'secondary' && 'border border-border-strong bg-panel',
        ICON_SIZES[size], className,
      )}
    />
  )
})

/** A react-router link styled as a button. */
export function ButtonLink({ variant = 'secondary', size = 'md', className, ...p }: LinkProps & { variant?: Variant; size?: Size }) {
  return <Link {...p} className={buttonClass(variant, size, className)} />
}

/** A plain <a> (downloads, external) styled as a button. */
export function ButtonAnchor({ variant = 'secondary', size = 'md', className, children, ...p }:
  AnchorHTMLAttributes<HTMLAnchorElement> & { variant?: Variant; size?: Size; children: ReactNode }) {
  return <a {...p} className={buttonClass(variant, size, className)}>{children}</a>
}
