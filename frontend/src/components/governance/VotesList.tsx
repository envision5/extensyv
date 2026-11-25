import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FileText } from 'lucide-react'
import { api } from '../../api/client'
import { usePollWhenOffline } from '../../api/live'
import type { Decision } from '../../types'
import { Avatar, Badge, Button, PanelHeader, Skeleton } from '../ui'
import ExportPreview from './ExportPreview'
import TallyBar from './TallyBar'

const CHOICE_TONE = { approve: 'success', reject: 'danger', abstain: 'neutral' } as const

/** A voting-rule decision in the Room: the live tally, who voted what (GET /votes), and the written resolution once decided. */
export default function VotesPanel({ d, nameOf }: { d: Decision; nameOf: (u: string) => string }) {
  const { t } = useTranslation()
  const poll = usePollWhenOffline()
  const [resolution, setResolution] = useState(false)
  const votes = useQuery({ queryKey: ['votes', d.id], queryFn: () => api.votes(d.id), refetchInterval: poll })
  const labels = Object.fromEntries(d.options.map((o) => [o.id, o.label]))
  const tally = votes.data?.tally ?? d.tally
  const voted = new Set((votes.data?.votes ?? []).filter((v) => v.iteration === d.iteration).map((v) => v.user_id))
  const waiting = (d.voters ?? []).filter((u) => !voted.has(u))
  return (
    <section aria-labelledby="votes-heading" className="border-b border-border" data-testid="votes">
      <PanelHeader id="votes-heading" title={t(`governance.rule.${d.rule}`)}
        action={d.status === 'decided' && <Button size="sm" variant="ghost" onClick={() => setResolution(true)} data-testid="resolution"><FileText aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('governance.resolution')}</Button>} />
      <div className="space-y-3 px-3 py-3">
        {tally && <TallyBar tally={tally} labels={labels} />}
        {votes.isPending && <Skeleton className="h-10" />}
        <ul className="divide-y divide-border rounded-md border border-border empty:hidden" data-testid="vote-list">
          {(votes.data?.votes ?? []).filter((v) => v.iteration === d.iteration).map((v) => (
            <li key={v.user_id} className="px-2.5 py-2 text-sm">
              <span className="flex items-center gap-2">
                <Avatar name={v.name} size="xs" />
                <span className="min-w-0 flex-1 truncate text-fg">{v.name}</span>
                <Badge tone={CHOICE_TONE[v.choice]}>{t(`governance.choice.${v.choice}`)}</Badge>
              </span>
              {v.option_label && <span className="mt-0.5 block truncate pl-7 text-xs text-muted">{v.option_label}</span>}
              {v.note && <span className="mt-0.5 block pl-7 text-xs text-fg">“{v.note}”</span>}
            </li>
          ))}
          {waiting.map((u) => (
            <li key={u} className="flex items-center gap-2 px-2.5 py-2 text-sm">
              <Avatar name={nameOf(u)} size="xs" /><span className="min-w-0 flex-1 truncate text-muted">{nameOf(u)}</span><span className="text-xs text-faint">{t('governance.notVotedYet')}</span>
            </li>
          ))}
        </ul>
      </div>
      <ExportPreview open={resolution} onClose={() => setResolution(false)} title={t('governance.resolutionTitle', { title: d.title })}
        htmlUrl={api.resolutionUrl(d.id, 'html')} pdfUrl={api.resolutionUrl(d.id, 'pdf')} />
    </section>
  )
}
