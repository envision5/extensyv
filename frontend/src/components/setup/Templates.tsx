import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Trash2 } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, Checkbox, ErrorNote, IconButton, Input, Switch, useToast } from '../ui'
import { formatLabel } from '../../lib/format'

/** Save what is on the Setup form as a template. A template holds the Extensyv, never a mandate. */
export function SaveTemplate({ draft, disabled }: { draft: () => unknown; disabled?: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [shared, setShared] = useState(false)
  const save = useMutation({
    mutationFn: () => api.saveTemplate({ name: name.trim(), draft: draft(), shared }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['templates'] }); toast(t('setup.templates.saved', { name: name.trim() })); setOpen(false); setName(''); setShared(false) },
  })
  if (!open) return <Button variant="ghost" size="sm" disabled={disabled} onClick={() => setOpen(true)} data-testid="template-open">{t('setup.templates.save')}</Button>
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) save.mutate() }} data-testid="template-form">
      <Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder={t('setup.templates.name')} aria-label={t('setup.templates.name')} data-testid="template-name" />
      <Checkbox label={t('setup.templates.share')} description={t('setup.templates.shareHint')} checked={shared} onChange={(e) => setShared(e.target.checked)} />
      <ErrorNote error={save.error} />
      <div className="flex gap-2">
        <Button type="submit" size="sm" variant="primary" disabled={!name.trim()} loading={save.isPending} data-testid="template-save">{t('common.save')}</Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
      </div>
    </form>
  )
}

/** Your templates and the ones colleagues shared. You change and remove only your own. */
export function TemplateList() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['templates'], queryFn: api.templates })
  const refresh = () => qc.invalidateQueries({ queryKey: ['templates'] })
  const share = useMutation({ mutationFn: (v: { id: string; shared: boolean }) => api.patchTemplate(v.id, { shared: v.shared }), onSuccess: refresh })
  const remove = useMutation({ mutationFn: (id: string) => api.deleteTemplate(id), onSuccess: refresh })
  if (!list.data?.length) return null
  return (
    <div data-testid="template-list">
      <ul className="divide-y divide-border rounded-md border border-border">
        {list.data.map((x) => (
          <li key={x.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-base">
            <span className="min-w-0 flex-1">
              <span className="block font-medium text-fg">{x.name}</span>
              <span className="block text-sm text-muted">{formatLabel(x.format)} · {t('setup.templates.counts', { decisions: x.decisions, people: x.invitees })}</span>
            </span>
            {!x.mine && <Badge dot={false}>{t('setup.templates.shared')}</Badge>}
            {x.mine && (
              <>
                <Switch checked={x.shared} onCheckedChange={(v) => share.mutate({ id: x.id, shared: v })} label={t('setup.templates.shared')} />
                <IconButton size="sm" aria-label={t('setup.templates.remove', { name: x.name })} onClick={() => remove.mutate(x.id)}>
                  <Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                </IconButton>
              </>
            )}
          </li>
        ))}
      </ul>
      <ErrorNote error={share.error ?? remove.error} />
    </div>
  )
}
