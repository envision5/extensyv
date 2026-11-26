import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Badge, Button, ErrorNote, Field, SkeletonList, Switch, Textarea } from '../ui'
import type { ReservedClass, ReservedRule } from '../../types'
const KEY = ['reserved']
function useReserved() {
  return useQuery({ queryKey: KEY, queryFn: api.reserved })
}
function useRefresh() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: KEY })
}
function ClassName({ c }: { c: ReservedClass }) {
  const { t } = useTranslation()
  return (
    <div className="min-w-0">
      <div className="text-base text-fg">{t(`reserved.classes.${c.id}.label`)}</div>
      <div className="text-sm text-muted">{t(`reserved.classes.${c.id}.description`)}</div>
    </div>
  )
}
function RuleForm({ onAdd, busy, error }: { onAdd: (text: string) => Promise<unknown>; busy: boolean; error: unknown }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  return (
    <form
      className="space-y-2"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!text.trim()) return
        try { await onAdd(text.trim()); setText('') } catch { /* shown by ErrorNote */ }
      }}
    >
      <Field label={t('reserved.ruleLabel')}>
        <Textarea rows={2} maxLength={500} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={t('reserved.rulePlaceholder')} data-testid="reserved-rule-input" />
      </Field>
      <ErrorNote error={error} />
      <Button type="submit" size="sm" loading={busy} disabled={!text.trim()} data-testid="reserved-rule-add">{t('reserved.addRule')}</Button>
    </form>
  )
}
function Rules({ rules, onRemove, empty, removing }: { rules: ReservedRule[]; onRemove: (id: string) => void; empty: string; removing: boolean }) {
  const { t } = useTranslation()
  if (!rules.length) return <p className="text-sm text-muted">{empty}</p>
  return (
    <ul className="divide-y divide-border rounded-md border border-border" data-testid="reserved-rules">
      {rules.map((r) => (
        <li key={r.id} className="flex items-start justify-between gap-3 px-3 py-2.5">
          <div className="min-w-0 text-base text-fg">
            {r.text} <Badge dot={false} className="ml-1 align-middle">{t('reserved.judged')}</Badge>
          </div>
          <Button size="sm" variant="ghost" disabled={removing} onClick={() => onRemove(r.id)}>{t('reserved.remove')}</Button>
        </li>
      ))}
    </ul>
  )
}
/** The signed-in person's own list: every class with its state, and their rules in words. */
export function MyReservedList() {
  const { t } = useTranslation()
  const q = useReserved()
  const refresh = useRefresh()
  const addClass = useMutation({ mutationFn: api.addReservedClass, onSuccess: refresh })
  const addRule = useMutation({ mutationFn: api.addReservedRule, onSuccess: refresh })
  const remove = useMutation({ mutationFn: api.removeReserved, onSuccess: refresh })
  if (q.isPending) return <SkeletonList rows={4} />
  if (q.error) return <ErrorNote error={q.error} />
  const { classes, my_rules } = q.data
  return (
    <div className="space-y-6">
      <ul className="divide-y divide-border rounded-md border border-border" data-testid="reserved-classes">
        {classes.map((c) => (
          <li key={c.id} className="flex items-start justify-between gap-3 px-3 py-2.5" data-testid={`reserved-${c.id}`}>
            <div className="min-w-0">
              <ClassName c={c} />
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <Badge tone={c.on ? 'success' : 'neutral'} dot={false}>{t(`reserved.state.${c.state}`)}</Badge>
                <Badge dot={false}>{t('reserved.enforced')}</Badge>
                <span className="text-xs text-muted">{t(`reserved.note.${c.state}`)}</span>
              </div>
            </div>
            {c.removable_by_me && c.personal_entry_id && (
              <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(c.personal_entry_id!)}>
                {t('reserved.remove')}
              </Button>
            )}
            {c.state === 'relaxed' && (
              <Button size="sm" disabled={addClass.isPending} onClick={() => addClass.mutate(c.id)}>{t('reserved.keepForMe')}</Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorNote error={addClass.error ?? remove.error} />
      <div className="space-y-3">
        <div>
          <h3 className="text-base font-medium text-fg">{t('reserved.myRules')}</h3>
          <p className="text-sm text-muted">{t('reserved.myRulesHint')}</p>
          <p className="text-xs text-muted">{t('reserved.judgedHint')}</p>
        </div>
        <Rules rules={my_rules} onRemove={(id) => remove.mutate(id)} empty={t('reserved.noRules')} removing={remove.isPending} />
        <RuleForm onAdd={(text) => addRule.mutateAsync(text)} busy={addRule.isPending} error={addRule.error} />
      </div>
      {q.data.org_rules.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-base font-medium text-fg">{t('reserved.orgRules')}</h3>
          <ul className="divide-y divide-border rounded-md border border-border">
            {q.data.org_rules.map((r) => (
              <li key={r.id} className="px-3 py-2.5 text-base text-fg">{r.text} <Badge dot={false} className="ml-1 align-middle">{t('reserved.judged')}</Badge></li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
/** The organization's list, for admins: switch shipped classes off or on, and keep organization rules. */
export function OrgReservedList() {
  const { t } = useTranslation()
  const q = useReserved()
  const refresh = useRefresh()
  const relax = useMutation({ mutationFn: api.relaxReservedClass, onSuccess: refresh })
  const reinstate = useMutation({ mutationFn: api.removeOrgReserved, onSuccess: refresh })
  const addRule = useMutation({ mutationFn: api.addOrgReservedRule, onSuccess: refresh })
  if (q.isPending) return <SkeletonList rows={4} />
  if (q.error) return <ErrorNote error={q.error} />
  const busy = relax.isPending || reinstate.isPending
  return (
    <div className="max-w-2xl space-y-6">
      <ul className="divide-y divide-border rounded-md border border-border" data-testid="org-reserved-classes">
        {q.data.classes.map((c) => (
          <li key={c.id} className="px-3 py-1.5" data-testid={`org-reserved-${c.id}`}>
            <Switch
              label={t(`reserved.classes.${c.id}.label`)}
              description={c.floor ? t('reserved.note.floor') : t(`reserved.classes.${c.id}.description`)}
              checked={!c.org_relaxed}
              disabled={c.floor || busy}
              onCheckedChange={(on) => {
                if (on && c.org_relax_entry_id) reinstate.mutate(c.org_relax_entry_id)
                if (!on) relax.mutate(c.id)
              }}
            />
          </li>
        ))}
      </ul>
      <ErrorNote error={relax.error ?? reinstate.error} />
      <div className="space-y-3">
        <div>
          <h3 className="text-base font-medium text-fg">{t('reserved.orgRules')}</h3>
          <p className="text-sm text-muted">{t('reserved.orgRulesHint')}</p>
        </div>
        <Rules rules={q.data.org_rules} onRemove={(id) => reinstate.mutate(id)} empty={t('reserved.orgNoRules')} removing={busy} />
        <RuleForm onAdd={(text) => addRule.mutateAsync(text)} busy={addRule.isPending} error={addRule.error} />
      </div>
    </div>
  )
}
