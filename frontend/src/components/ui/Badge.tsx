import type { HTMLAttributes, ReactNode } from 'react'
import { Circle, CircleAlert, CircleCheck, CircleDot, CircleX, Flag, type LucideIcon } from 'lucide-react'
import type { Tone } from '../../lib/format'
import { cn } from './cn'

const TONE_BG: Record<Tone, string> = {
  neutral: 'bg-subtle', info: 'bg-info-subtle', success: 'bg-success-subtle', warning: 'bg-warning-subtle',
  danger: 'bg-danger-subtle', accent: 'bg-transparent ring-1 ring-inset ring-accent/40',
}
export const TONE_TEXT: Record<Tone, string> = {
  neutral: 'text-muted', info: 'text-info', success: 'text-success', warning: 'text-warning', danger: 'text-danger', accent: 'text-accent',
}
export const TONE_DOT: Record<Tone, string> = {
  neutral: 'bg-faint', info: 'bg-info', success: 'bg-success', warning: 'bg-warning', danger: 'bg-danger', accent: 'bg-accent',
}
const TONE_ICON: Record<Tone, LucideIcon> = {
  neutral: Circle, info: CircleDot, success: CircleCheck, warning: CircleAlert, danger: CircleX, accent: Flag,
}

/** A status chip: a tone-colored icon and a label in the text color, on a faint tint. Color never stands alone. */
export function Badge({ tone = 'neutral', icon, children, className, dot, ...p }: {
  tone?: Tone; icon?: LucideIcon | null; children: ReactNode; className?: string
  /** a plain tag without a status icon */
  dot?: boolean
} & HTMLAttributes<HTMLSpanElement>) {
  const Icon = icon === null || dot === false ? null : icon ?? TONE_ICON[tone]
  return (
    <span
      {...p}
      className={cn(
        'inline-flex h-5 max-w-full shrink-0 items-center gap-1 rounded-sm px-1.5 text-xs font-medium whitespace-nowrap text-fg',
        TONE_BG[tone], className,
      )}
    >
      {Icon && <Icon aria-hidden className={cn('h-3 w-3 shrink-0', TONE_TEXT[tone])} strokeWidth={2} />}
      <span className="truncate">{children}</span>
    </span>
  )
}
export const StatusChip = Badge

/** A count pill for nav items and tabs. */
export function Count({ children, strong, className }: { children: ReactNode; strong?: boolean; className?: string }) {
  return (
    <span className={cn(
      'inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 text-xs font-medium tabular-nums',
      strong ? 'bg-inverse text-on-inverse' : 'bg-subtle text-muted', className,
    )}>
      {children}
    </span>
  )
}
