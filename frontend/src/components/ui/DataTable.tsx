import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react'
import { cn } from './cn'
import { ErrorState, Skeleton, SkeletonGroup } from './feedback'

export interface Column<T> {
  id: string
  header: ReactNode
  cell: (row: T) => ReactNode
  /** sort key; columns without one are not sortable */
  sort?: (row: T) => string | number
  align?: 'left' | 'right'
  /** CSS width, e.g. '8rem' or '30%' */
  width?: string
  /** hide below this breakpoint */
  hideBelow?: 'sm' | 'md' | 'lg' | 'xl' | '2xl'
  /** takes the width the other columns leave and truncates its cells, instead of widening the table past its panel
   *  (its cells should truncate, and the other columns should have widths) */
  grow?: boolean
  className?: string
  /** skeleton bar width for the loading state */
  skeleton?: string
}

const HIDE = { sm: 'max-sm:hidden', md: 'max-md:hidden', lg: 'max-lg:hidden', xl: 'max-xl:hidden', '2xl': 'max-2xl:hidden' }

/** Records as a table: sortable headers, sticky header, row hover, keyboard row navigation (↑/↓, Enter),
 * density-aware rows, right-aligned numeric columns, and designed loading, empty and error states. */
export function DataTable<T>({
  columns, rows, rowKey, onOpen, rowTestId, loading, error, onRetry, empty, caption, initialSort, selectedKey, className, rowClassName,
}: {
  columns: Column<T>[]
  rows: T[] | undefined
  rowKey: (row: T) => string
  /** row click / Enter */
  onOpen?: (row: T) => void
  rowTestId?: string | ((row: T) => string)
  loading?: boolean
  error?: unknown
  onRetry?: () => void
  empty?: ReactNode
  caption: string
  initialSort?: { id: string; dir: 'asc' | 'desc' }
  selectedKey?: string | null
  className?: string
  rowClassName?: (row: T) => string | undefined
}) {
  const [sort, setSort] = useState(initialSort ?? null)
  const body = useRef<HTMLTableSectionElement>(null)
  const sorted = useMemo(() => {
    if (!rows) return []
    const col = sort && columns.find((c) => c.id === sort.id)
    if (!col?.sort) return rows
    const k = col.sort
    return [...rows].sort((a, b) => {
      const x = k(a), y = k(b)
      const r = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })
      return sort!.dir === 'asc' ? r : -r
    })
  }, [rows, sort, columns])

  const toggle = (id: string) =>
    setSort((s) => (s?.id === id ? (s.dir === 'asc' ? { id, dir: 'desc' } : null) : { id, dir: 'asc' }))

  const onKey = (e: KeyboardEvent<HTMLTableRowElement>, row: T) => {
    const trs = Array.from(body.current?.querySelectorAll<HTMLTableRowElement>('tr[data-row]') ?? [])
    const i = trs.indexOf(e.currentTarget)
    if (e.key === 'ArrowDown' || e.key === 'j') { e.preventDefault(); trs[Math.min(i + 1, trs.length - 1)]?.focus() }
    else if (e.key === 'ArrowUp' || e.key === 'k') { e.preventDefault(); trs[Math.max(i - 1, 0)]?.focus() }
    else if (e.key === 'Home') { e.preventDefault(); trs[0]?.focus() }
    else if (e.key === 'End') { e.preventDefault(); trs[trs.length - 1]?.focus() }
    else if (e.key === 'Enter' && onOpen && e.target === e.currentTarget) { e.preventDefault(); onOpen(row) }
  }

  const align = (c: Column<T>) => (c.align === 'right' ? 'text-right tabular-nums' : 'text-left')
  const pad = 'px-3 first:pl-4 last:pr-4'
  const showSkeleton = loading && !rows
  const showError = !!error && !rows

  return (
    <div className={cn('overflow-x-auto lg:overflow-x-visible', className)}>
      <table className="w-full border-separate border-spacing-0 text-base">
        <caption className="sr-only">{caption}</caption>
        <colgroup>{columns.map((c) => <col key={c.id} style={c.width ? { width: c.width } : undefined} className={c.hideBelow && HIDE[c.hideBelow]} />)}</colgroup>
        <thead>
          <tr>
            {columns.map((c) => {
              const active = sort?.id === c.id
              return (
                <th
                  key={c.id} scope="col"
                  aria-sort={active ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : c.sort ? 'none' : undefined}
                  className={cn(
                    'sticky top-0 z-[1] h-9 border-b border-border bg-panel align-middle text-xs font-medium whitespace-nowrap text-muted',
                    pad, align(c), c.hideBelow && HIDE[c.hideBelow], c.className,
                  )}
                >
                  {c.sort ? (
                    <button
                      type="button" onClick={() => toggle(c.id)}
                      className={cn('-mx-1 inline-flex h-7 items-center gap-1 rounded-sm px-1 hover:text-fg', active && 'text-fg', c.align === 'right' && 'flex-row-reverse')}
                    >
                      {c.header}
                      {active
                        ? (sort!.dir === 'asc' ? <ArrowUp aria-hidden className="h-3 w-3" strokeWidth={2} /> : <ArrowDown aria-hidden className="h-3 w-3" strokeWidth={2} />)
                        : <ChevronsUpDown aria-hidden className="h-3 w-3 opacity-50" strokeWidth={2} />}
                    </button>
                  ) : c.header}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody ref={body}>
          {showSkeleton && (
            <tr><td colSpan={columns.length} className="p-0">
              <SkeletonGroup label={`Loading ${caption.toLowerCase()}`}>
                <table className="w-full border-separate border-spacing-0"><tbody>
                  {Array.from({ length: 5 }, (_, i) => (
                    <tr key={i}>
                      {columns.map((c, j) => (
                        <td key={c.id} className={cn('h-row border-b border-border', pad, c.hideBelow && HIDE[c.hideBelow])} style={c.width ? { width: c.width } : undefined}>
                          <Skeleton className={cn('h-3', c.align === 'right' && 'ml-auto')} style={{ width: c.skeleton ?? (j === 0 ? `${70 - i * 6}%` : '60%') }} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody></table>
              </SkeletonGroup>
            </td></tr>
          )}
          {showError && (
            <tr><td colSpan={columns.length}><ErrorState error={error} onRetry={onRetry} /></td></tr>
          )}
          {rows && sorted.length === 0 && (
            <tr><td colSpan={columns.length}>{empty}</td></tr>
          )}
          {sorted.map((row) => {
            const key = rowKey(row)
            const testid = typeof rowTestId === 'function' ? rowTestId(row) : rowTestId
            return (
              <tr
                key={key} data-row data-testid={testid} tabIndex={onOpen ? 0 : undefined}
                aria-selected={selectedKey != null ? selectedKey === key : undefined}
                onClick={onOpen ? (e) => {
                  // let real links and buttons in the row do their own thing
                  if ((e.target as HTMLElement).closest('a,button,input,select,textarea,[role="menuitem"]')) return
                  onOpen(row)
                } : undefined}
                onKeyDown={(e) => onKey(e, row)}
                className={cn(
                  'group/row outline-none transition-colors',
                  onOpen && 'cursor-pointer hover:bg-hover focus-visible:bg-hover focus-visible:shadow-[inset_2px_0_0_var(--accent)]',
                  selectedKey === key && 'bg-selected',
                  rowClassName?.(row),
                )}
              >
                {columns.map((c) => (
                  <td key={c.id} className={cn('h-row cell border-b border-border align-middle', pad, align(c), c.hideBelow && HIDE[c.hideBelow], c.grow && 'max-w-0', c.className)}>
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
