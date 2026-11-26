import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { Field, Panel, Section, Select } from '../ui'

/** Which model argues for the person. Only what the organization offers is listed. With nothing offered the picker is not shown and
 * the organization's default is used. Once the mandate is locked the choice is locked with it. */
export function AgentModelPicker({ value, onChange, disabled }: { value: string | null; onChange: (id: string | null) => void; disabled?: boolean }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['ai-selectable'], queryFn: api.selectableModels, retry: false })
  const models = q.data ?? []
  const missing = !!value && q.isSuccess && !models.some((m) => m.id === value)  // not before the list has arrived
  if (models.length === 0 && !value) return null
  return (
    <Field label={t('ai.agent.label')} hint={missing ? t('ai.agent.gone') : disabled ? t('ai.agent.locked') : t('ai.agent.hint')}>
      <Select value={value ?? ''} disabled={disabled} onChange={(e) => onChange(e.target.value || null)} aria-invalid={missing && !disabled} data-testid="agent-model">
        <option value="">{t('ai.agent.default')}</option>
        {models.map((m) => <option key={m.id} value={m.id}>{m.label} · {m.provider_name}</option>)}
        {missing && <option value={value!}>{t('ai.agent.unavailable')}</option>}
      </Select>
    </Field>
  )
}

/** The picker as a section of the mandate page. Nothing is shown when the organization offers no choice. */
export function AgentModelSection({ panel, ...props }: { value: string | null; onChange: (id: string | null) => void; disabled?: boolean; panel?: boolean }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['ai-selectable'], queryFn: api.selectableModels, retry: false })
  if ((q.data ?? []).length === 0 && !props.value) return null
  const section = (
    <Section title={t('ai.agent.title')} description={t('ai.agent.lead')}>
      <AgentModelPicker {...props} />
    </Section>
  )
  return panel ? <Panel className="scroll-mt-4 p-5">{section}</Panel> : section
}