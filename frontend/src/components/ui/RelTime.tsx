import { fullDate, relTime } from '../../lib/format'
import { Tooltip } from './overlay'

/** "in 25 min" with the full, locale-formatted date on hover and in the dateTime attribute. */
export function RelTime({ iso, className, prefix }: { iso?: string | null; className?: string; prefix?: string }) {
  if (!iso) return <span className={className}>—</span>
  return (
    <Tooltip content={fullDate(iso)}>
      <time dateTime={iso} className={className}>{prefix}{relTime(iso)}</time>
    </Tooltip>
  )
}
