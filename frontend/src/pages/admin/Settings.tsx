import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Button, Checkbox, ErrorNote, Field, Input, Loading, Notice, Section, Select } from '../../components/ui'
import type { Org, OrgSettings } from '../../types'

/** "" means "not set" (null); otherwise a positive whole number. */
const toLimit = (s: string): number | null | undefined => {
  if (!s.trim()) return null
  const n = Number(s)
  return Number.isInteger(n) && n >= 1 ? n : undefined
}

function SettingsForm({ org }: { org: Org }) {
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
    <Section layout="settings" title="Settings" description="Limits and provisioning rules for the whole organization.">
      <form
        className="max-w-lg space-y-6"
        onSubmit={(e) => {
          e.preventDefault()
          if (valid) save.mutate({ retention_days: retentionDays, llm_monthly_call_budget: callBudget, jit_provisioning: jit, jit_default_role: jitRole })
        }}
      >
        <Field label="Retention (days)" hint="Closed Meenoes older than this are purged. Empty keeps them forever.">
          <Input inputMode="numeric" className="tabular-nums" value={retention} onChange={(e) => setRetention(e.target.value)} placeholder="Keep forever" data-testid="retention-days" />
        </Field>
        <Field label="LLM monthly call budget" hint="Model calls are refused once the organization reaches it in a calendar month. Empty means no limit.">
          <Input inputMode="numeric" className="tabular-nums" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="No limit" data-testid="llm-budget" />
        </Field>
        <Checkbox checked={jit} onChange={(e) => setJit(e.target.checked)} data-testid="jit"
          label="Just-in-time provisioning: create a membership on first SSO sign-in" />
        <Field label="Role for just-in-time members">
          <Select value={jitRole} disabled={!jit} onChange={(e) => setJitRole(e.target.value as 'member' | 'auditor')}>
            <option value="member">member</option>
            <option value="auditor">auditor</option>
          </Select>
        </Field>
        {!valid && <p className="text-sm text-danger">Limits must be whole numbers of 1 or more, or empty.</p>}
        <ErrorNote error={save.error} />
        {save.isSuccess && <Notice tone="success" role="status">Saved.</Notice>}
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="save-settings">Save settings</Button>
      </form>
    </Section>
  )
}

export default function Settings() {
  const org = useQuery({ queryKey: ['org'], queryFn: api.org })
  if (org.error) return <ErrorNote error={org.error} />
  if (!org.data) return <Loading />
  return <SettingsForm org={org.data} />
}
