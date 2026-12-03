import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Field, Input, Notice, Select, Switch, cn } from '../ui'
import { WEEKDAYS, defaultRule, ruleError, toggleWeekday, withFreq } from '../../lib/setup'
import { locale } from '../../i18n'
import type { RecurrenceRule } from '../../types'

export interface Repeat { rule: RecurrenceRule; leadHours: number }

/** "Repeat": each occurrence is a new Extensyv with the same people and agenda. Mandates start empty every time. */
export function RepeatControl({ start, value, onChange, defaultLeadHours = 24 }: {
  start: Date; value: Repeat | null; onChange: (r: Repeat | null) => void; defaultLeadHours?: number
}) {
  const { t } = useTranslation()
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
  const error = value ? ruleError(value.rule, value.leadHours) : null
  const preview = useQuery({
    queryKey: ['recurrence-preview', value?.rule, value?.leadHours],
    queryFn: () => api.previewRecurrence(value!.rule, 4),
    enabled: !!value && !error,
  })
  const set = (patch: Partial<RecurrenceRule>) => value && onChange({ ...value, rule: { ...value.rule, ...patch } })
  return (
    <div className="space-y-3" data-testid="repeat">
      <Switch checked={!!value} onCheckedChange={(on) => onChange(on ? { rule: defaultRule(start, tz), leadHours: defaultLeadHours } : null)}
        label={t('setup.repeat.label')} description={t('setup.repeat.description')} data-testid="repeat-switch" />
      {value && (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Field label={t('setup.repeat.freq')}>
              <Select value={value.rule.freq} onChange={(e) => onChange({ ...value, rule: withFreq(value.rule, e.target.value as RecurrenceRule['freq'], start) })} data-testid="repeat-freq">
                {(['daily', 'weekly', 'monthly'] as const).map((f) => <option key={f} value={f}>{t(`setup.repeat.freqs.${f}`)}</option>)}
              </Select>
            </Field>
            <Field label={t('setup.repeat.every')}>
              <Input type="number" min={1} max={52} value={value.rule.interval} onChange={(e) => set({ interval: Number(e.target.value) })} className="tabular-nums" data-testid="repeat-interval" />
            </Field>
            <Field label={t('setup.repeat.time')}>
              <Input type="time" value={value.rule.time} onChange={(e) => set({ time: e.target.value })} data-testid="repeat-time" />
            </Field>
            <Field label={t('setup.repeat.lead')} hint={t('setup.repeat.leadHint')}>
              <Input type="number" min={1} max={336} value={value.leadHours} onChange={(e) => onChange({ ...value, leadHours: Number(e.target.value) })} className="tabular-nums" data-testid="repeat-lead" />
            </Field>
          </div>
          {value.rule.freq === 'weekly' && (
            <div role="group" aria-label={t('setup.repeat.weekdays')} className="flex flex-wrap gap-1.5">
              {WEEKDAYS.map((d, i) => {
                const on = value.rule.weekdays?.includes(i) ?? false
                return (
                  <button key={d} type="button" aria-pressed={on} data-testid={`repeat-day-${i}`}
                    onClick={() => onChange({ ...value, rule: toggleWeekday(value.rule, i) })}
                    className={cn('h-8 min-w-11 rounded-md border px-2 text-sm', on ? 'border-accent bg-accent/10 text-fg' : 'border-border text-muted hover:bg-hover')}>
                    {t(`setup.repeat.days.${d}`)}
                  </button>
                )
              })}
            </div>
          )}
          {value.rule.freq === 'monthly' && (
            <Field label={t('setup.repeat.dayOfMonth')} className="w-40">
              <Input type="number" min={1} max={31} value={value.rule.day_of_month ?? ''} onChange={(e) => set({ day_of_month: Number(e.target.value) })} className="tabular-nums" data-testid="repeat-dom" />
            </Field>
          )}
          {error && <p role="alert" className="text-sm text-danger" data-testid="repeat-error">{t(`setup.repeat.error.${error}`)}</p>}
          {preview.data && (
            <p className="text-sm text-muted" data-testid="repeat-preview">
              {preview.data.describe}. {t('setup.repeat.next')} {preview.data.next.map((n) => new Date(n).toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })).join(' · ')}
            </p>
          )}
          <Notice tone="info">{t('setup.repeat.fresh')}</Notice>
        </>
      )}
    </div>
  )
}
