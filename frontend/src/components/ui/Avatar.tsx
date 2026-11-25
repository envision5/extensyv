import type { ReactElement } from 'react'
import { Bot } from 'lucide-react'
import { initials } from '../../lib/format'
import { cn } from './cn'
import { Tooltip } from './overlay'

/* ---------------------------------------------------------------- agent identity glyph
   Every person's advocate agent gets one of 16 small geometric marks in one of 8 muted hues, derived from a hash of
   the user id. The same person always gets the same glyph, so agents can be told apart at a glance in the Room,
   the agents panel and the ledger. */

function hash(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

export interface GlyphId { shape: number; hue: number }
export function glyphFor(userId: string): GlyphId {
  const h = hash(userId || '?')
  return { shape: h % 16, hue: (h >>> 4) % 8 }
}
export const glyphColor = (hue: number) => `var(--glyph-${hue})`

/** The 16 marks, in a 10×10 box, drawn with currentColor. */
const SHAPES: ReactElement[] = [
  <circle key="0" cx="5" cy="5" r="4" />,
  <path key="1" d="M1 6.5A4 4 0 0 1 9 6.5Z" />,
  <path key="2" d="M5 .8 9.2 5 5 9.2.8 5Z" />,
  <path key="3" d="M5 1.2 9 8.6H1Z" />,
  <rect key="4" x="1.6" y="1.6" width="6.8" height="6.8" rx=".6" />,
  <g key="5"><rect x="1.8" y="1.4" width="2.2" height="7.2" rx=".5" /><rect x="6" y="1.4" width="2.2" height="7.2" rx=".5" /></g>,
  <g key="6"><rect x="1.4" y="1.6" width="7.2" height="1.6" rx=".5" /><rect x="1.4" y="4.2" width="7.2" height="1.6" rx=".5" /><rect x="1.4" y="6.8" width="7.2" height="1.6" rx=".5" /></g>,
  <circle key="7" cx="5" cy="5" r="3.1" fill="none" stroke="currentColor" strokeWidth="1.8" />,
  <path key="8" d="M4 1h2v3h3v2H6v3H4V6H1V4h3Z" />,
  <path key="9" d="M2.2 .8 5 3.6 7.8.8l1.4 1.4L6.4 5l2.8 2.8-1.4 1.4L5 6.4 2.2 9.2.8 7.8 3.6 5 .8 2.2Z" />,
  <path key="10" d="M1.2 3.2 5 7l3.8-3.8" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />,
  <g key="11"><circle cx="2.9" cy="5" r="1.9" /><circle cx="7.1" cy="5" r="1.9" /></g>,
  <path key="12" d="M1.4 8.6V1.4a7.2 7.2 0 0 1 7.2 7.2Z" />,
  <path key="13" d="M1.4 1.4h7.2L1.4 8.6h7.2Z" />,
  <path key="14" d="M5 .8 8.7 2.9v4.2L5 9.2 1.3 7.1V2.9Z" />,
  <g key="15"><rect x="1.4" y="1.4" width="7.2" height="2.6" rx=".6" /><circle cx="5" cy="7" r="1.9" /></g>,
]

/** Just the agent's mark (round rail dots, legends). */
export function GlyphMark({ userId, size = 10, className, title }: { userId: string; size?: number; className?: string; title?: string }) {
  const g = glyphFor(userId)
  return (
    <svg
      viewBox="0 0 10 10" width={size} height={size} fill="currentColor" className={cn('shrink-0', className)}
      style={{ color: glyphColor(g.hue) }} role={title ? 'img' : undefined} aria-label={title} aria-hidden={title ? undefined : true}
    >
      {SHAPES[g.shape]}
    </svg>
  )
}

/* ---------------------------------------------------------------- avatar */

export type AvatarSize = 'xs' | 'sm' | 'md' | 'lg'
const SIZE_PX: Record<AvatarSize, number> = { xs: 20, sm: 24, md: 28, lg: 32 }
const TEXT: Record<AvatarSize, string> = { xs: 'text-[9px]', sm: 'text-[10px]', md: 'text-[11px]', lg: 'text-xs' }

/** A person: plain initials. Their agent (agent + userId): the same initials inside a ring in the agent's hue, with
 * its glyph as a small badge at the lower right. The tooltip says whose agent it is. */
export function Avatar({ name, agent, userId, size = 'md', className, tooltip = true }: {
  name: string; agent?: boolean; userId?: string; size?: AvatarSize; className?: string; tooltip?: boolean
}) {
  const px = SIZE_PX[size]
  if (!agent) {
    return (
      <span
        aria-hidden title={tooltip ? name : undefined}
        style={{ width: px, height: px }}
        className={cn('inline-flex shrink-0 select-none items-center justify-center rounded-full border border-border bg-subtle font-medium text-muted', TEXT[size], className)}
      >
        {initials(name)}
      </span>
    )
  }
  const g = glyphFor(userId ?? name)
  const color = glyphColor(g.hue)
  const badge = Math.max(10, Math.round(px * 0.46))
  const face = (
    <span aria-hidden className={cn('relative inline-flex shrink-0 select-none', className)} style={{ width: px, height: px }} data-agent-glyph={`${g.shape}-${g.hue}`}>
      <span
        className={cn('inline-flex h-full w-full items-center justify-center rounded-full bg-panel font-semibold', TEXT[size])}
        style={{ color, boxShadow: `inset 0 0 0 1.5px ${color}` }}
      >
        {initials(name)}
      </span>
      <span
        className="absolute -right-1 -bottom-1 inline-flex items-center justify-center rounded-full bg-panel"
        style={{ width: badge, height: badge, boxShadow: '0 0 0 1px var(--border)' }}
      >
        <GlyphMark userId={userId ?? name} size={Math.round(badge * 0.66)} />
      </span>
    </span>
  )
  if (!tooltip) return face
  return (
    <Tooltip content={<span className="inline-flex items-center gap-1.5"><Bot aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{name}'s agent</span>}>
      {face}
    </Tooltip>
  )
}

/** Overlapping avatars with a "+n" tail. */
export function AvatarStack({ people, max = 4, size = 'sm', label }: {
  people: { id: string; name: string }[]; max?: number; size?: AvatarSize; label?: string
}) {
  const shown = people.slice(0, max)
  const rest = people.length - shown.length
  const px = SIZE_PX[size]
  return (
    <span className="inline-flex items-center" role="img" aria-label={label ?? `Participants: ${people.map((p) => p.name).join(', ')}`}>
      {shown.map((p, i) => (
        <span key={p.id} className={cn('rounded-full ring-2 ring-panel', i > 0 && '-ml-1')} title={p.name}>
          <Avatar name={p.name} size={size} tooltip={false} />
        </span>
      ))}
      {rest > 0 && (
        <span
          aria-hidden style={{ height: px, minWidth: px }}
          className="-ml-1.5 inline-flex items-center justify-center rounded-full bg-subtle px-1 text-[10px] font-medium text-muted ring-2 ring-panel tabular-nums"
        >
          +{rest}
        </span>
      )}
    </span>
  )
}
