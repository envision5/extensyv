import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, Input, Loading, Notice, Section } from '../../components/ui'
import { numberOrNull } from '../../lib/ai'
import type { AppSettingRow, OrgSettings } from '../../types'

const GROUPS: AppSettingRow['group'][] = ['setup', 'measurement', 'notifications']

function Form({ rows }: { rows: AppSettingRow[] }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  // what is typed: empty means "use the platform's value"
  const [typed, setTyped] = useState<Record<string, string>>(() => Object.fromEntries(rows.map((r) => [r.key, r.custom ? String(r.value) : ''])))
  const parsed = Object.fromEntries(rows.map((r) => {
    const n = numberOrNull(typed[r.key] ?? '', r.min, r.max)
    return [r.key, n === undefined || (n !== null && r.kind === 'int' && !Number.isInteger(n)) ? undefined : n]
  }))
  const valid = rows.every((r) => parsed[r.key] !== undefined)
  const changed = rows.filter((r) => parsed[r.key] !== (r.custom ? r.value : null))
  const save = useMutation({
    mutationFn: () => api.updateOrgSettings(Object.fromEntries(changed.map((r) => [r.key, parsed[r.key]])) as OrgSettings),
    onSuccess: (o) => { qc.setQueryData(['org'], o); qc.invalidateQueries({ queryKey: ['app-settings'] }) },
  })
  return (
    <form className="max-w-2xl space-y-8" onSubmit={(e) => { e.preventDefault(); if (valid && changed.length) save.mutate() }}>
      {GROUPS.map((g) => {
        const group = rows.filter((r) => r.group === g)
        return group.length === 0 ? null : (
          <section key={g} aria-labelledby={`as-${g}`} className="space-y-4">
            <h3 id={`as-${g}`} className="text-base font-medium text-fg">{t(`appSettings.group.${g}`)}</h3>
            {group.map((r) => (
              <Field key={r.key} label={t(`appSettings.${r.key}.label`)}
                hint={<>{t(`appSettings.${r.key}.hint`)} {t('appSettings.range', { min: r.min, max: r.max, platform: r.default })}</>}>
                <div className="flex items-center gap-2">
                  <Input inputMode="decimal" className="max-w-40 tabular-nums" value={typed[r.key] ?? ''} placeholder={String(r.default)}
                    onChange={(e) => setTyped({ ...typed, [r.key]: e.target.value })} aria-invalid={parsed[r.key] === undefined} data-testid={`app-${r.key}`} />
                  {r.custom && <Badge dot={false}>{t('appSettings.custom')}</Badge>}
                </div>
              </Field>
            ))}
          </section>
        )
      })}
      {!valid && <p role="alert" className="text-sm text-danger">{t('appSettings.invalid')}</p>}
      <ErrorNote error={save.error} />
      {save.isSuccess && changed.length === 0 && <Notice tone="success" role="status">{t('admin.saved')}</Notice>}
      <Button type="submit" variant="primary" disabled={!valid || changed.length === 0} loading={save.isPending} data-testid="app-save">{t('appSettings.save')}</Button>
    </form>
  )
}

/** The numbers an organization can tune, each with its limits and the platform's value. Empty means the platform's value. */
export default function AppSettings() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['app-settings'], queryFn: api.appSettings })
  return (
    <Section layout="settings" title={t('appSettings.title')} description={t('appSettings.lead')}>
      {q.error ? <ErrorNote error={q.error} /> : !q.data ? <Loading /> : <Form key={JSON.stringify(q.data.map((r) => [r.key, r.value, r.custom]))} rows={q.data} />}
    </Section>
  )
}
