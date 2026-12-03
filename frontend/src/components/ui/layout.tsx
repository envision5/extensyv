import { Fragment, useId, type HTMLAttributes, type ReactNode } from 'react'
import { locale } from '../../i18n'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDownRight, ArrowUpRight, ChevronRight, Minus } from 'lucide-react'
import { cn } from './cn'
import { niceTop } from '../../lib/niceTop'

/* ---------------------------------------------------------------- page header */

export interface Crumb { label: ReactNode; to?: string }

export function Breadcrumbs({ items, className }: { items: Crumb[]; className?: string }) {
  const { t } = useTranslation()
  if (!items.length) return null
  return (
    <nav aria-label={t('common.breadcrumb')} className={cn('min-w-0 overflow-hidden', className)}>
      <ol className="flex min-w-0 items-center gap-1 text-sm text-muted">
        {items.map((c, i) => {
          const last = i === items.length - 1
          return (
            <Fragment key={i}>
              <li className={cn('min-w-0', last ? 'truncate text-fg' : 'shrink-0 max-sm:hidden')} aria-current={last ? 'page' : undefined}>
                {c.to && !last ? <Link to={c.to} className="rounded-sm hover:text-fg">{c.label}</Link> : c.label}
              </li>
              {!last && <li aria-hidden className="shrink-0 max-sm:hidden"><ChevronRight className="h-3.5 w-3.5 text-faint" strokeWidth={1.5} /></li>}
            </Fragment>
          )
        })}
      </ol>
    </nav>
  )
}

/** Title (24px semibold), one line of meta below it, actions on the right. Breadcrumbs live in the top bar. */
export function PageHeader({ title, titleTestId, meta, actions, children, className, eyebrow }: {
  title: ReactNode; titleTestId?: string; meta?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; eyebrow?: ReactNode
}) {
  return (
    <header className={cn('mb-6 flex flex-wrap items-start justify-between gap-x-6 gap-y-3', className)}>
      <div className="w-full min-w-0 sm:w-auto sm:flex-1">
        {eyebrow && <div className="mb-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">{eyebrow}</div>}
        <h1 className="text-xl font-semibold text-fg" data-testid={titleTestId}>{title}</h1>
        {meta && <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">{meta}</div>}
        {children}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}

/** A dot between meta items. */
export const Sep = () => <span aria-hidden className="text-faint">·</span>

/* ---------------------------------------------------------------- sections & panels */

/** A titled block. layout="settings": title and description on the left, controls on the right (from lg). */
export function Section({ title, description, action, children, className, layout = 'stack', ...p }: {
  title?: ReactNode; description?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; layout?: 'stack' | 'settings'
} & Omit<HTMLAttributes<HTMLElement>, 'title'>) {
  const id = useId()
  if (layout === 'settings') {
    return (
      <section {...p} aria-labelledby={title ? id : undefined}
        className={cn('grid gap-x-10 gap-y-4 border-t border-border pt-6 first:border-t-0 first:pt-0 lg:grid-cols-[15rem_minmax(0,1fr)]', className)}>
        <div className="min-w-0">
          {title && <h2 id={id} className="text-base font-semibold text-fg">{title}</h2>}
          {description && <p className="mt-1 text-sm text-muted">{description}</p>}
          {action && <div className="mt-3">{action}</div>}
        </div>
        <div className="min-w-0">{children}</div>
      </section>
    )
  }
  return (
    <section {...p} aria-labelledby={title ? id : undefined} className={cn('min-w-0', className)}>
      {(title || action) && (
        <header className="mb-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            {title && <h2 id={id} className="text-base font-semibold text-fg">{title}</h2>}
            {description && <p className="mt-0.5 max-w-[72ch] text-sm text-muted">{description}</p>}
          </div>
          {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

/** A bordered surface. Panels nest concentrically: 8px outside, 6px controls inside. */
export function Panel({ children, className, ...p }: { children: ReactNode; className?: string } & HTMLAttributes<HTMLDivElement>) {
  return <div {...p} className={cn('rounded-lg border border-border bg-panel shadow-panel', className)}>{children}</div>
}

export function PanelHeader({ title, action, className, id }: { title: ReactNode; action?: ReactNode; className?: string; id?: string }) {
  return (
    <div className={cn('flex h-10 items-center justify-between gap-3 border-b border-border px-3', className)}>
      <h2 id={id} className="truncate text-sm font-semibold text-fg">{title}</h2>
      {action}
    </div>
  )
}

/** Label / value pairs. */
export function DL({ items, className, labelWidth = '9rem' }: { items: [ReactNode, ReactNode][]; className?: string; labelWidth?: string }) {
  return (
    <dl className={cn('divide-y divide-border', className)}>
      {items.map(([k, v], i) => (
        <div key={i} className="grid gap-x-6 gap-y-0.5 py-2 sm:grid-cols-[var(--dl-w)_minmax(0,1fr)]" style={{ ['--dl-w' as string]: labelWidth }}>
          <dt className="text-sm text-muted">{k}</dt>
          <dd className="min-w-0 text-base text-fg">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

/* ---------------------------------------------------------------- stat */

/** A figure with its label and the change against the previous period (arrow + words, never color alone). */
export function Stat({ label, value, unit, delta, deltaLabel, hint, invert, testid }: {
  label: ReactNode; value: ReactNode; unit?: ReactNode; delta?: number | null; deltaLabel?: string; hint?: ReactNode; invert?: boolean; testid?: string
}) {
  const { t } = useTranslation()
  const good = delta == null || delta === 0 ? null : invert ? delta < 0 : delta > 0
  const Arrow = delta == null || delta === 0 ? Minus : delta > 0 ? ArrowUpRight : ArrowDownRight
  return (
    <div className="min-w-0 px-4 py-3" data-testid={testid}>
      <div className="text-sm leading-snug text-muted text-pretty">{label}</div>
      <div className="mt-1 flex items-baseline gap-1">
        <span className="text-xl font-semibold text-fg tabular-nums">{value}</span>
        {unit && <span className="text-sm text-muted">{unit}</span>}
      </div>
      {delta !== undefined && (
        <div className="mt-0.5 flex items-center gap-1 text-xs text-muted tabular-nums">
          <Arrow aria-hidden className={cn('h-3.5 w-3.5', good === true && 'text-success', good === false && 'text-danger')} strokeWidth={1.75} />
          {delta == null ? t('common.noEarlier') : <>{delta > 0 ? '+' : ''}{new Intl.NumberFormat(locale(), { maximumFractionDigits: 1 }).format(delta)} {deltaLabel ?? t('common.vsLastMonth')}</>}
        </div>
      )}
      {hint && delta === undefined && <div className="mt-0.5 truncate text-xs text-muted">{hint}</div>}
    </div>
  )
}

/* ---------------------------------------------------------------- small pieces */

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd className={cn('inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-sm border border-border-strong bg-panel px-1 font-mono text-[11px] leading-none text-muted', className)}>
      {children}
    </kbd>
  )
}

/** The wordmark: "Extensyv" in Newsreader with a short vermilion rule. */
export function Wordmark({ size = 'md', className }: { size?: 'sm' | 'md' | 'lg'; className?: string }) {
  return (
    <span className={cn('relative inline-flex items-baseline font-serif font-medium leading-none tracking-[-0.01em] text-fg',
      size === 'lg' ? 'text-[28px]' : size === 'sm' ? 'text-[17px]' : 'text-[20px]', className)} translate="no">
      Extensyv
      <span aria-hidden className={cn('ml-[3px] inline-block rounded-full bg-accent', size === 'lg' ? 'h-[6px] w-[6px]' : 'h-[4px] w-[4px]')} />
    </span>
  )
}

/** A tiny line chart, drawn as one polyline. */
export function Sparkline({ values, width = 72, height = 20, className, label }: {
  values: number[]; width?: number; height?: number; className?: string; label?: string
}) {
  if (values.length < 2) return null
  const max = Math.max(...values, 0.0001)
  const min = Math.min(...values, 0)
  const span = max - min || 1
  const step = width / (values.length - 1)
  const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(height - 2 - ((v - min) / span) * (height - 4)).toFixed(1)}`)
  const last = pts[pts.length - 1].split(',')
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className={cn('overflow-visible', className)}
      role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <polyline points={pts.join(' ')} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={last[0]} cy={last[1]} r="2" fill="currentColor" />
    </svg>
  )
}

/** A small line chart for a short monthly series, in the same viewBox at any width: a zero baseline, a round top tick,
 * an area under the line, a dot on every point and the last one (the current period) emphasised. Every point has a
 * hover title. Heights compare honestly because the axis always starts at zero. */
export function MiniLine({ points, height = 76, className, label, format = (v) => String(v) }: {
  points: { key: string; label: string; value: number; title?: string }[]; height?: number; className?: string; label?: string
  format?: (v: number) => string
}) {
  if (!points.length) return null
  const W = 190, padL = 20, padR = 8, padT = 8, padB = 16
  const innerW = W - padL - padR, innerH = height - padT - padB
  const top = niceTop(Math.max(...points.map((p) => p.value), 0))
  const x = (i: number) => (points.length === 1 ? padL + innerW / 2 : padL + (i * innerW) / (points.length - 1))
  const y = (v: number) => padT + innerH - (Math.min(v, top) / top) * innerH
  const base = padT + innerH
  const line = points.map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`)
  const last = points.length - 1
  return (
    <svg viewBox={`0 0 ${W} ${height}`} className={cn('h-auto w-full overflow-visible', className)}
      role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <line x1={padL} x2={W - padR} y1={y(top)} y2={y(top)} stroke="var(--border)" strokeWidth={1} strokeDasharray="2 3" />
      <line x1={padL} x2={W - padR} y1={base} y2={base} stroke="var(--border)" strokeWidth={1} />
      <text x={padL - 4} y={y(top) + 3} textAnchor="end" fontSize="9" fill="var(--faint)" className="tabular-nums">{format(top)}</text>
      <text x={padL - 4} y={base + 3} textAnchor="end" fontSize="9" fill="var(--faint)" className="tabular-nums">0</text>
      {points.length > 1 && (
        <>
          <polygon points={`${x(0).toFixed(1)},${base} ${line.join(' ')} ${x(last).toFixed(1)},${base}`} fill="var(--fg)" opacity={0.08} />
          <polyline points={line.join(' ')} fill="none" stroke="var(--fg)" strokeOpacity={0.6} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
        </>
      )}
      {points.map((p, i) => (
        <g key={p.key}>
          <circle cx={x(i)} cy={y(p.value)} r={i === last ? 3 : 2} fill="var(--fg)" opacity={i === last ? 1 : 0.6} />
          <circle cx={x(i)} cy={y(p.value)} r={8} fill="transparent"><title>{p.title ?? `${p.label}: ${format(p.value)}`}</title></circle>
          <text x={x(i)} y={height - 3} textAnchor="middle" fontSize="9" fill={i === last ? 'var(--fg)' : 'var(--faint)'}>{p.label}</text>
        </g>
      ))}
    </svg>
  )
}/** A thin progress bar with its numbers. */
export function Progress({ value, total, className }: { value: number; total: number; className?: string }) {
  const pctv = total ? Math.round((value / total) * 100) : 0
  return (
    <span className={cn('inline-flex w-full items-center gap-2', className)}>
      <span className="h-1 min-w-10 flex-1 overflow-hidden rounded-full bg-subtle" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={value} aria-label={`${value} of ${total}`}>
        <span className="block h-full rounded-full bg-fg/70" style={{ width: `${pctv}%` }} />
      </span>
      <span className="shrink-0 text-sm text-muted tabular-nums">{value}/{total}</span>
    </span>
  )
}

/* ---------------------------------------------------------------- tables (class names for hand-built tables) */

export const TABLE = 'w-full border-collapse text-base'
export const THEAD = 'border-b border-border text-left'
export const TH = 'h-9 px-3 align-middle text-xs font-medium text-muted whitespace-nowrap first:pl-4 last:pr-4'
export const TBODY = 'divide-y divide-border'
export const TD = 'cell px-3 align-top first:pl-4 last:pr-4'
