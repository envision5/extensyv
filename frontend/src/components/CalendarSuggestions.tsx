import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { CalendarDays, Repeat, Users } from 'lucide-react'
import { ApiError, api } from '../api/client'
import { formatLabel, when } from '../lib/format'
import type { CalendarEvent } from '../types'
import { Badge, Button, ErrorNote, Panel, PanelHeader, SkeletonList, Tooltip } from './ui'

/** Not connected (409) or not on this server (404): the section is hidden instead of erroring. */
const hidden = (e: unknown) => e instanceof ApiError && [404, 405, 409, 501].includes(e.status)

/** "From your calendar": upcoming meetings that could be an Extensyv, with why; Convert opens Setup prefilled. */
export default function CalendarSuggestions() {
  const { t } = useTranslation()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['calendar', 'upcoming'], queryFn: api.calendarUpcoming, retry: false, staleTime: 5 * 60_000 })
  const convert = useMutation({
    mutationFn: (e: CalendarEvent) => api.calendarConvert(e.provider, e.event_id),
    onSuccess: (draft) => nav('/extensyvs/new', { state: { draft } }),
  })
  if (hidden(q.error)) return null
  const events = (q.data ?? []).filter((e) => e.could_be_extensyv).sort((a, b) => b.score - a.score).slice(0, 5)
  if (q.data && events.length === 0) return null
  return (
    <Panel aria-labelledby="from-calendar" data-testid="from-calendar">
      <PanelHeader id="from-calendar" title={<span className="flex items-center gap-2"><CalendarDays aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('home.calendar.title')}</span>}
        action={q.data && <span className="text-sm text-muted">{t('home.calendar.count', { count: events.length })}</span>} />
      {q.isPending && <SkeletonList rows={2} />}
      {!!q.error && <div className="p-3"><ErrorNote error={q.error} onRetry={() => q.refetch()} /></div>}
      <ul className="divide-y divide-border">
        {events.map((e) => (
          <li key={e.event_id} className="flex flex-wrap items-start gap-3 px-4 py-3 sm:flex-nowrap" data-testid="calendar-event">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-base">
                <span className="font-medium text-fg">{e.title}</span>
                <Badge dot={false}>{formatLabel(e.suggested_format)}</Badge>
              </p>
              <p className="mt-0.5 flex flex-wrap items-center gap-x-3 text-sm text-muted tabular-nums">
                <time dateTime={e.start}>{when(e.start)}</time>
                <span className="inline-flex items-center gap-1"><Users aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{e.attendee_count}</span>
                {e.recurring && <span className="inline-flex items-center gap-1"><Repeat aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{t('home.calendar.recurring')}</span>}
                <Tooltip content={t('home.calendar.scoreHint')}><span>{t('home.calendar.score', { score: e.score })}</span></Tooltip>
              </p>
              <p className="mt-1 text-sm text-fg">{t('home.calendar.why')} <span className="text-muted">{e.reasons.join(' · ') || e.reason}</span></p>
            </div>
            <Button size="sm" onClick={() => convert.mutate(e)} loading={convert.isPending && convert.variables?.event_id === e.event_id} data-testid="calendar-convert">
              {t('home.calendar.convert')}
            </Button>
          </li>
        ))}
      </ul>
      {!!convert.error && <div className="px-4 pb-3"><ErrorNote error={convert.error} /></div>}
    </Panel>
  )
}
