import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Button, Checkbox, ErrorNote, Field, Input, Loading, Notice, Section, Select } from '../../components/ui'
import type { Org, OrgSettings } from '../../types'
import AppSettings from './AppSettings'

/** "" means "not set" (null); otherwise a positive whole number. */
const toLimit = (s: string): number | null | undefined => {
  if (!s.trim()) return null
  const n = Number(s)
  return Number.isInteger(n) && n >= 1 ? n : undefined
}

function SettingsForm({ org }: { org: Org }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const s = org.settings ?? {}
  const [retention, setRetention] = useState(s.retention_days?.toString() ?? '')
  const [budget, setBudget] = useState(s.llm_monthly_call_budget?.toString() ?? '')
  const [jit, setJit] = useState(!!s.jit_provisioning)
  const [jitRole, setJitRole] = useState<'member' | 'auditor'>(s.jit_default_role ?? 'member')
  const retentionDays = toLimit(retention)
  const callBudget = toLimit(budget)
  const valid = retentionDays !== undefined && callBudget !== undefined
  const save = useMutation({
    mutationFn: (b: OrgSettings) => api.updateOrgSettings(b),
    onSuccess: (o) => qc.setQueryData(['org'], o),
  })
  return (
    <Section layout="settings" title={t('admin.settings.title')} description={t('admin.settings.lead')}>
      <form
        className="max-w-lg space-y-6"
        onSubmit={(e) => {
          e.preventDefault()
          if (valid) save.mutate({ retention_days: retentionDays, llm_monthly_call_budget: callBudget, jit_provisioning: jit, jit_default_role: jitRole })
        }}
      >
        <Field label={t('admin.settings.retention')} hint={t('admin.settings.retentionHint')}>
          <Input inputMode="numeric" className="tabular-nums" value={retention} onChange={(e) => setRetention(e.target.value)} placeholder={t('admin.settings.keepForever')} data-testid="retention-days" />
        </Field>
        <Field label={t('admin.settings.budget')} hint={t('admin.settings.budgetHint')}>
          <Input inputMode="numeric" className="tabular-nums" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder={t('admin.settings.noLimit')} data-testid="llm-budget" />
        </Field>
        <Checkbox checked={jit} onChange={(e) => setJit(e.target.checked)} data-testid="jit"
          label={t('admin.settings.jit')} />
        <Field label={t('admin.settings.jitRole')}>
          <Select value={jitRole} disabled={!jit} onChange={(e) => setJitRole(e.target.value as 'member' | 'auditor')}>
            <option value="member">{t('role.member')}</option>
            <option value="auditor">{t('role.auditor')}</option>
          </Select>
        </Field>
        {!valid && <p className="text-sm text-danger">{t('admin.settings.invalid')}</p>}
        <ErrorNote error={save.error} />
        {save.isSuccess && <Notice tone="success" role="status">{t('admin.saved')}</Notice>}
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="save-settings">{t('admin.settings.save')}</Button>
      </form>
    </Section>
  )
}

export default function Settings() {
  const org = useQuery({ queryKey: ['org'], queryFn: api.org })
  if (org.error) return <ErrorNote error={org.error} />
  if (!org.data) return <Loading />
  return (
    <div className="space-y-10">
      <SettingsForm org={org.data} />
      <AppSettings />
    </div>
  )
}
