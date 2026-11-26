import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Sparkles } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ErrorNote, Field, Notice, Select, Textarea } from '../ui'
import type { SetupDraft } from '../../types'

/** "Describe the meeting": a few words become a draft the owner reads before anything fills the form. Nothing is created here,
 * and a suggested limit only reaches the form when its box is ticked. */
export function DescribePanel({ onApply }: { onApply: (draft: SetupDraft, ticked: ReadonlySet<number>) => void }) {
  const { t } = useTranslation()
  const [intent, setIntent] = useState('')
  const [draft, setDraft] = useState<SetupDraft | null>(null)
  const [ticked, setTicked] = useState<ReadonlySet<number>>(new Set())
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
  const templates = useQuery({ queryKey: ['templates'], queryFn: api.templates })
  const make = useMutation({
    mutationFn: () => api.setupDraft({ intent: intent.trim(), tz }),
    onSuccess: (d) => { setDraft(d); setTicked(new Set()) },
  })
  const fromTemplate = useMutation({
    mutationFn: (id: string) => api.useTemplate(id),
    onSuccess: (d) => { setDraft(null); onApply(d, new Set()) },
  })
  const toggle = (i: number) => setTicked((s) => { const n = new Set(s); if (n.has(i)) n.delete(i); else n.add(i); return n })
  return (
    <div className="space-y-4" data-testid="describe">
      <div className="space-y-3">
        <Field label={t('setup.describe.label')} hint={t('setup.describe.hint')}>
          <Textarea rows={3} value={intent} maxLength={6000} onChange={(e) => setIntent(e.target.value)}
            placeholder={t('setup.describe.placeholder')} data-testid="describe-intent" />
        </Field>
        <div className="flex flex-wrap items-end gap-3">
          <Button type="button" variant="primary" disabled={!intent.trim()} loading={make.isPending} data-testid="describe-go"
            onClick={() => { if (intent.trim()) make.mutate() }}>
            <Sparkles aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('setup.describe.go')}
          </Button>
          {(templates.data?.length ?? 0) > 0 && (
            <Field label={t('setup.templates.use')} className="w-64">
              <Select value="" onChange={(e) => e.target.value && fromTemplate.mutate(e.target.value)} data-testid="template-pick">
                <option value="">{t('setup.templates.choose')}</option>
                {templates.data!.map((x) => <option key={x.id} value={x.id}>{x.name}{x.mine ? '' : ` (${t('setup.templates.shared')})`}</option>)}
              </Select>
            </Field>
          )}
        </div>
        <ErrorNote error={make.error ?? fromTemplate.error} />
      </div>
      {draft && (
        <div className="space-y-3 rounded-lg border border-border p-4" data-testid="draft-result">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-base font-medium text-fg">{draft.title}</span>
            <Badge dot={false}>{t(`setup.describe.by.${draft.source.drafted_by ?? 'offline'}`)}</Badge>
          </div>
          {draft.live_recommended && (
            <Notice tone="warning" data-testid="live-recommended">
              <strong className="font-medium">{t('setup.describe.live')}</strong> {draft.live_reason}
            </Notice>
          )}
          {draft.notes.length > 0 && (
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted" data-testid="draft-notes">{draft.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
          )}
          {draft.unmatched.length > 0 && (
            <p className="text-sm text-muted" data-testid="draft-unmatched">{t('setup.describe.unmatched', { names: draft.unmatched.join(', ') })}</p>
          )}
          {draft.suggested_constraints.length > 0 && (
            <fieldset data-testid="draft-suggestions">
              <legend className="text-sm font-medium text-fg">{t('setup.describe.suggested')}</legend>
              <p className="mb-1 text-sm text-muted">{t('setup.describe.suggestedHint')}</p>
              {draft.suggested_constraints.map((c, i) => (
                <Checkbox key={i} label={c.label} description={t('setup.describe.youWrote', { quote: c.quote })}
                  checked={ticked.has(i)} onChange={() => toggle(i)} data-testid={`suggest-${i}`} />
              ))}
            </fieldset>
          )}
          <Button variant="primary" onClick={() => onApply(draft, ticked)} data-testid="draft-apply">{t('setup.describe.apply')}</Button>
        </div>
      )}
    </div>
  )
}
