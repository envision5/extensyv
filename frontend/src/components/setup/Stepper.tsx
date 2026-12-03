import { Fragment } from 'react'
import { useTranslation } from 'react-i18next'
import { Check } from 'lucide-react'
import { cn } from '../ui'
import type { StepKey } from '../../lib/wizard'

export interface StepItem { key: StepKey; label: string; done: boolean; locked: boolean }

/** The progress of the New Extensyv form. Every step that can be opened is a button; a step you cannot reach yet is disabled.
 * Below the sm breakpoint the labels give way to numbers, and a line above names the current step. */
export function Stepper({ steps, current, onSelect }: { steps: StepItem[]; current: StepKey; onSelect: (k: StepKey) => void }) {
  const { t } = useTranslation()
  const at = Math.max(0, steps.findIndex((s) => s.key === current))
  return (
    <nav aria-label={t('setup.sectionsNav')} data-testid="stepper">
      <p className="mb-2 text-sm text-muted sm:hidden" aria-hidden>
        {t('setup.wizard.stepOf', { current: at + 1, total: steps.length })} · <span className="font-medium text-fg">{steps[at]?.label}</span>
      </p>
      <ol className="flex items-center gap-1.5">
        {steps.map((s, i) => {
          const on = s.key === current
          return (
            <Fragment key={s.key}>
              {i > 0 && <li aria-hidden className={cn('h-px min-w-2 flex-1', i <= at ? 'bg-fg' : 'bg-border')} />}
              <li className="shrink-0">
                <button
                  type="button" disabled={s.locked} onClick={() => onSelect(s.key)} aria-current={on ? 'step' : undefined} data-testid={`step-${s.key}`}
                  className={cn(
                    'inline-flex h-8 items-center gap-2 rounded-md pr-2 pl-1 text-sm transition-colors pointer-coarse:min-h-11 max-sm:px-1',
                    on ? 'font-medium text-fg' : s.locked ? 'cursor-not-allowed text-faint' : 'text-muted hover:bg-hover hover:text-fg',
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs tabular-nums',
                      on ? 'border-fg bg-fg text-bg' : s.done ? 'border-success text-success' : 'border-border',
                    )}
                  >
                    {s.done && !on ? <Check className="h-3.5 w-3.5" strokeWidth={2} /> : i + 1}
                  </span>
                  <span className="max-sm:sr-only">{s.label}</span>
                  {s.done && !on && <span className="sr-only">{t('setup.done')}</span>}
                </button>
              </li>
            </Fragment>
          )
        })}
      </ol>
    </nav>
  )
}
