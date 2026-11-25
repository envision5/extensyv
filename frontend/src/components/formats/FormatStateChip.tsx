import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleDot, CircleX, Hourglass, LoaderCircle, type LucideIcon } from 'lucide-react'
import type { Tone } from '../../lib/format'
import type { FormatState } from '../../types'
import { Badge } from '../ui'

const STATE: Record<FormatState, { tone: Tone; icon: LucideIcon }> = {
  waiting: { tone: 'neutral', icon: Hourglass },
  running: { tone: 'info', icon: LoaderCircle },
  outcome_ready: { tone: 'warning', icon: CircleDot },
  approved: { tone: 'success', icon: CircleCheck },
  failed: { tone: 'danger', icon: CircleX },
  'n/a': { tone: 'neutral', icon: CircleDot },
}

/** waiting / running / outcome ready / approved / failed, with its icon. */
export default function FormatStateChip({ state }: { state: FormatState }) {
  const { t } = useTranslation()
  const s = STATE[state] ?? STATE.waiting
  return <Badge tone={s.tone} icon={s.icon} data-testid="format-state" data-state={state}>{t(`formats.state.${state === 'n/a' ? 'na' : state}`)}</Badge>
}
