import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { Button, ErrorNote, Field, Input, Panel, Select } from '../../components/ui'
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
    <Panel title="Settings">
      <form
        className="max-w-lg space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (valid) save.mutate({ retention_days: retentionDays, llm_monthly_call_budget: callBudget, jit_provisioning: jit, jit_default_role: jitRole })
        }}
      >
        <Field label="Retention (days)" hint="Closed Meenoes older than this are purged. Empty keeps them forever.">
          <Input inputMode="numeric" value={retention} onChange={(e) => setRetention(e.target.value)} placeholder="Keep forever" data-testid="retention-days" />
        </Field>
        <Field label="LLM monthly call budget" hint="Model calls are refused once the organization reaches it in a calendar month. Empty means no limit.">
          <Input inputMode="numeric" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="No limit" data-testid="llm-budget" />
        </Field>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={jit} onChange={(e) => setJit(e.target.checked)} data-testid="jit" />
          Just-in-time provisioning: create a membership on first SSO sign-in
        </label>
        <Field label="Role for just-in-time members">
          <Select value={jitRole} disabled={!jit} onChange={(e) => setJitRole(e.target.value as 'member' | 'auditor')}>
            <option value="member">member</option>
            <option value="auditor">auditor</option>
          </Select>
        </Field>
        {!valid && <p className="text-sm text-red-600">Limits must be whole numbers of 1 or more, or empty.</p>}
        <ErrorNote error={save.error} />
        {save.isSuccess && <p role="status" className="text-sm text-emerald-700">Saved.</p>}
        <Button type="submit" variant="primary" disabled={!valid || save.isPending} data-testid="save-settings">Save settings</Button>
      </form>
    </Panel>
  )
}

export default function Settings() {
  const org = useQuery({ queryKey: ['org'], queryFn: api.org })
  if (org.error) return <ErrorNote error={org.error} />
  if (!org.data) return <p className="text-sm text-slate-500">Loading…</p>
  return <SettingsForm org={org.data} />
}
