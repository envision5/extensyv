import { useTranslation } from 'react-i18next'
import { Hourglass, Users } from 'lucide-react'
import { tallySegments } from '../../lib/governance'
import { fullDate, num, relTime, type Tone } from '../../lib/format'
import type { Tally } from '../../types'
import { Badge, Tooltip, cn } from '../ui'

export const TALLY_TONE: Record<Tally['status'], Tone> = { waiting_notice: 'warning', open: 'info', passed: 'success', failed: 'danger' }

/** The live tally as one compact bar with its numbers: approvals per option, against, abstain, not yet voted. */
export default function TallyBar({ tally, labels, compact, className }: {
  tally: Tally; labels: Record<string, string>; compact?: boolean; className?: string
}) {
  const { t } = useTranslation()
  const s = tallySegments(tally, labels)
  const w = (n: number) => `${(n / s.total) * 100}%`
  const lead = s.options[0]
  const summary = t('governance.tally.aria', {
    cast: tally.cast, eligible: tally.eligible, reject: tally.reject, abstain: tally.abstain,
    options: s.options.map((o) => `${o.label}: ${o.n}`).join(', '),
  })
  return (
    <div className={cn('min-w-0', className)} data-testid="tally">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="text-sm text-fg tabular-nums" data-testid="tally-cast">
          {t('governance.tally.cast', { cast: num(tally.cast), eligible: num(tally.eligible) })}
        </span>
        <span className="flex flex-wrap items-center gap-1.5">
          {tally.quorum_required > 0 && (
            <Badge tone={tally.quorum_met ? 'success' : 'neutral'} icon={Users} data-testid="tally-quorum">
              {t(tally.quorum_met ? 'governance.tally.quorumMet' : 'governance.tally.quorumNeeded', { count: tally.quorum_required })}
            </Badge>
          )}
          <Badge tone={TALLY_TONE[tally.status]} data-testid="tally-status">{t(`governance.tally.status.${tally.status}`)}</Badge>
        </span>
      </div>
      <div role="img" aria-label={summary} className="mt-1.5 flex h-2 w-full overflow-hidden rounded-full bg-subtle">
        {s.options.filter((o) => o.n > 0).map((o) => (
          <span key={o.id} className={cn('h-full border-r border-panel last:border-r-0', o === lead ? 'bg-success' : 'bg-success/45')} style={{ width: w(o.n) }} />
        ))}
        {s.reject > 0 && <span className="h-full border-r border-panel bg-danger" style={{ width: w(s.reject) }} />}
        {s.abstain > 0 && <span className="h-full bg-faint/60" style={{ width: w(s.abstain) }} />}
      </div>
      {!compact && (
        <ul className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted tabular-nums">
          {s.options.map((o) => (
            <li key={o.id} className="flex min-w-0 items-center gap-1.5">
              <span aria-hidden className={cn('h-2 w-2 shrink-0 rounded-sm', o === lead && o.n > 0 ? 'bg-success' : 'bg-success/45')} />
              <span className="max-w-[16rem] truncate text-fg">{o.label}</span><span>{num(o.n)}</span>
            </li>
          ))}
          <li className="flex items-center gap-1.5"><span aria-hidden className="h-2 w-2 rounded-sm bg-danger" />{t('governance.tally.against')} {num(s.reject)}</li>
          <li className="flex items-center gap-1.5"><span aria-hidden className="h-2 w-2 rounded-sm bg-faint/60" />{t('governance.tally.abstain')} {num(s.abstain)}</li>
          <li className="flex items-center gap-1.5"><span aria-hidden className="h-2 w-2 rounded-sm border border-border-strong" />{t('governance.tally.notVoted')} {num(s.remaining)}</li>
        </ul>
      )}
      {tally.status === 'waiting_notice' && (
        <p className="mt-1.5 flex items-center gap-1.5 text-sm text-fg" data-testid="tally-opens">
          <Hourglass aria-hidden className="h-3.5 w-3.5 text-warning" strokeWidth={1.75} />
          <Tooltip content={fullDate(tally.opens_at)}><span>{t('governance.tally.opensIn', { when: relTime(tally.opens_at) })}</span></Tooltip>
        </p>
      )}
      {tally.status === 'open' && tally.voting_open && !compact && (
        <p className="mt-1 text-xs text-muted">{t('governance.tally.closes', { when: relTime(tally.closes_at) })}</p>
      )}
      {tally.reason && tally.status !== 'waiting_notice' && !compact && <p className="mt-1 text-xs text-muted">{tally.reason}</p>}
      {tally.blockers && tally.blockers.length > 0 && (
        <ul className="mt-1.5 space-y-1">
          {tally.blockers.map((b) => (
            <li key={b} className="flex items-start gap-1.5 text-sm text-fg"><Hourglass aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />{b}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
