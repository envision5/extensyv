import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Send, X } from 'lucide-react'
import { api } from '../../api/client'
import { Button, ErrorNote, IconButton, Input, Kbd, Textarea, useToast } from '../ui'

/** The line prefixes the backend reads in a posted update (schemas/api.py FormatUpdateIn). */
export const STATUS_PREFIXES = ['blocker:', 'ask:', 'decide:', 'next:'] as const
export const RETRO_PREFIXES = ['+', '-', '>'] as const

/** "Post my update" for the status format (and retro notes): free text, with the prefixes it parses, and blockers. */
export default function UpdateComposer({ extensyvId, format }: { extensyvId: string; format: 'status' | 'retro' }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const id = useId()
  const [text, setText] = useState('')
  const [blockers, setBlockers] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const post = useMutation({
    mutationFn: () => api.postUpdate(extensyvId, text.trim(), [...blockers, draft].map((b) => b.trim()).filter(Boolean)),
    onSuccess: (entry) => {
      setText(''); setBlockers([]); setDraft('')
      // A pass was already running, so the digest that lands first will not have this. Say so, rather than
      // showing the same "included in the digest" note that would then look like a lie.
      toast(t(entry.queued ? 'formats.update.queued' : 'formats.update.posted'), 'success')
    },

    onSettled: () => { qc.invalidateQueries({ queryKey: ['format', extensyvId] }); qc.invalidateQueries({ queryKey: ['outcome', extensyvId] }) },
  })
  const prefixes = format === 'status' ? STATUS_PREFIXES : RETRO_PREFIXES
  const insert = (p: string) => setText((v) => (v && !v.endsWith('\n') ? `${v}\n${p} ` : `${v}${p} `))
  const send = () => { if (text.trim() && !post.isPending) post.mutate() }
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); send() }} data-testid="update-composer">
      <div>
        <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-fg">{t(format === 'status' ? 'formats.update.label' : 'formats.update.retroLabel')}</label>
        <Textarea
          id={id} rows={5} value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} data-testid="update-text"
          placeholder={t(format === 'status' ? 'formats.update.placeholder' : 'formats.update.retroPlaceholder')}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send() } }}
          aria-describedby={`${id}-hint`}
        />
        <div id={`${id}-hint`} className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span>{t('formats.update.prefixes')}</span>
          {prefixes.map((p) => (
            <button key={p} type="button" onClick={() => insert(p)} className="inline-flex h-6 items-center gap-1 rounded-sm border border-border bg-panel px-1.5 font-mono text-[11px] text-fg hover:bg-hover pointer-coarse:h-11">
              {p}<span className="font-sans text-muted">{t(`formats.update.prefix.${p === '+' ? 'plus' : p === '-' ? 'minus' : p === '>' ? 'gt' : p.replace(':', '')}`)}</span>
            </button>
          ))}
        </div>
      </div>
      {format === 'status' && (
        <div>
          <div className="text-sm font-medium text-fg">{t('formats.update.blockers')}</div>
          {blockers.length > 0 && (
            <ul className="mt-1.5 space-y-1">
              {blockers.map((b, i) => (
                <li key={i} className="flex items-center gap-2 rounded-md border border-border px-2.5 py-1 text-sm text-fg">
                  <span className="min-w-0 flex-1">{b}</span>
                  <IconButton size="sm" aria-label={t('common.remove')} onClick={() => setBlockers(blockers.filter((_, j) => j !== i))}><X aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></IconButton>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-1.5 flex gap-2">
            <Input aria-label={t('formats.update.addBlocker')} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={t('formats.update.blockerPlaceholder')}
              onKeyDown={(e) => { if (e.key === 'Enter' && draft.trim()) { e.preventDefault(); setBlockers([...blockers, draft.trim()]); setDraft('') } }} />
            <Button disabled={!draft.trim() || blockers.length >= 20} onClick={() => { setBlockers([...blockers, draft.trim()]); setDraft('') }}>
              <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('common.add')}
            </Button>
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={!text.trim()} loading={post.isPending} data-testid="update-post">
          {!post.isPending && <Send aria-hidden className="h-4 w-4" strokeWidth={1.5} />}{t('formats.update.post')}
        </Button>
        <span className="text-xs text-muted"><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> · {t('formats.update.rerun')}</span>
      </div>
      <ErrorNote error={post.error} />
    </form>
  )
}
