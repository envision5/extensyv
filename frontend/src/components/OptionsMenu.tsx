import { useTranslation } from 'react-i18next'
import { Check, ChevronDown, Hourglass } from 'lucide-react'
import { Button, Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger, cn } from './ui'

export interface PickableOption {
  /** the option the response approves */
  optionId?: string
  label: string
  recommended?: boolean
  /** what still stands in the way; an option with blockers can be read but not chosen */
  blockers: string[]
}

/**
 * Every option on a card, in a drop-down, for cards with more than two. The card shows the first two as buttons;
 * this is how the person reaches the rest without the bar growing a row per option.
 */
export default function OptionsMenu({ options, disabled, onPick }: {
  options: PickableOption[]
  disabled?: boolean
  onPick: (optionId?: string) => void
}) {
  const { t } = useTranslation()
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="secondary" disabled={disabled} data-testid="card-options-menu" aria-haspopup="menu">
          {t('card.seeAll', { count: options.length })}
          <ChevronDown aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.5} />
        </Button>
      </MenuTrigger>
      <MenuContent align="start" className="max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] w-[min(32rem,calc(100vw-2rem))] overflow-y-auto">
        <MenuLabel>{t('card.allOptions')}</MenuLabel>
        {options.map((o, i) => (
          <MenuItem
            key={`${o.optionId}-${i}`} disabled={o.blockers.length > 0} data-testid={`card-option-${o.optionId}`}
            className="h-auto! items-start py-1.5 whitespace-normal pointer-coarse:h-auto!"
            onSelect={() => onPick(o.optionId)}
          >
            <Check aria-hidden className={cn('mt-0.5 h-4 w-4 shrink-0', o.recommended ? 'text-fg' : 'text-transparent')} strokeWidth={2} />
            <span className="min-w-0 flex-1">
              <span className={cn('block', o.recommended && 'font-medium')}>
                {o.label}
                {o.recommended && <span className="ml-1.5 text-xs font-medium text-muted">{t('card.recommended')}</span>}
              </span>
              {o.blockers.map((b) => (
                <span key={b} className="mt-0.5 flex items-start gap-1.5 text-sm text-muted" data-testid="card-blocker">
                  <Hourglass aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />{b}
                </span>
              ))}
            </span>
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  )
}
