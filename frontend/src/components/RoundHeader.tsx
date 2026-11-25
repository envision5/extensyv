import { useTranslation } from 'react-i18next'
import { ROUND_NAMES } from '../lib/format'

export default function RoundHeader({ iteration, round, showIteration, label }: { iteration: number; round: number; showIteration: boolean; label?: string }) {
  const { t } = useTranslation()
  const name = label ?? (round < 0 ? t('room.notes') : ROUND_NAMES[round] ?? t('room.roundN', { n: round }))
  return (
    <div className="flex items-center gap-3 px-3 pt-3 pb-1" data-testid="round-header" id={`round-${iteration}-${round}`}>
      <h3 className="shrink-0 text-xs font-medium text-muted">
        {showIteration && <>{t('room.passN', { n: iteration })} · </>}{name}
      </h3>
      <span aria-hidden className="h-px flex-1 bg-border" />
    </div>
  )
}