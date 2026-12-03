import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FileSignature, GraduationCap, ListChecks, Plus, Vote } from 'lucide-react'
import { api, useMyId } from '../../api/client'
import { usePollWhenOffline } from '../../api/live'
import type { Extensyv } from '../../types'
import {
  Button, EmptyState, ErrorState, Menu, MenuContent, MenuItem, MenuTrigger, Panel, PanelHeader, SkeletonList,
} from '../ui'
import { CourseCard } from './Courses'
import { CourseDialog } from './CourseAuthoring'
import { PollCard, PollDialog } from './Polls'
import { SignatureCard, SignatureDialog } from './Signatures'
type Dlg = 'poll' | 'course' | 'signature' | null
/** The Follow-ups tab of an Extensyv: polls, courses and documents to sign, with what the owner can add. */
export function ExtensyvFollowUps({ extensyv }: { extensyv: Extensyv }) {
  const { t } = useTranslation()
  const me = useMyId()
  const poll = usePollWhenOffline(8000)
  const [dlg, setDlg] = useState<Dlg>(null)
  const q = useQuery({ queryKey: ['followups', extensyv.id], queryFn: () => api.followups(extensyv.id), refetchInterval: poll === false ? 30_000 : poll })
  const isOwner = extensyv.owner_id === me
  const people = extensyv.participants.map((p) => ({ id: p.user_id, name: p.name }))
  const others = people.filter((p) => p.id !== extensyv.owner_id)
  const add = q.data?.can_create && (
    <Menu>
      <MenuTrigger asChild><Button size="sm" variant="primary" data-testid="new-followup"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('followups.create.menu')}</Button></MenuTrigger>
      <MenuContent align="end">
        <MenuItem onSelect={() => setDlg('poll')} data-testid="new-poll"><Vote aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('followups.create.poll')}</MenuItem>
        <MenuItem onSelect={() => setDlg('course')} data-testid="new-course"><GraduationCap aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('followups.create.course')}</MenuItem>
        <MenuItem onSelect={() => setDlg('signature')} data-testid="new-signature"><FileSignature aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{t('followups.create.signature')}</MenuItem>
      </MenuContent>
    </Menu>
  )
  if (q.isPending) return <SkeletonList rows={3} />
  if (q.error) return <Panel><ErrorState error={q.error} onRetry={() => q.refetch()} /></Panel>
  const d = q.data
  const none = !d.polls.length && !d.courses.length && !d.signatures.length
  const section = (title: string, count: number, children: React.ReactNode, testid: string) => count > 0 && (
    <Panel data-testid={testid}><PanelHeader title={<>{title} <span className="ml-1 text-xs font-normal text-muted tabular-nums">{count}</span></>} /><div className="divide-y divide-border">{children}</div></Panel>
  )
  return (
    <div className="space-y-4" data-testid="followups">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-[72ch] text-sm text-muted">{t('followups.lead')}</p>
        {add}
      </div>
      {none && <Panel><EmptyState icon={ListChecks} title={t('followups.empty')}>{isOwner ? t('followups.emptyBody') : t('followups.emptyViewer')}</EmptyState></Panel>}
      {section(t('followups.section.polls'), d.polls.length, d.polls.map((p) => <PollCard key={p.id} poll={p} extensyvId={extensyv.id} isOwner={isOwner} />), 'polls')}
      {section(t('followups.section.courses'), d.courses.length, d.courses.map((c) => <CourseCard key={c.id} course={c} extensyvId={extensyv.id} />), 'courses')}
      {section(t('followups.section.signatures'), d.signatures.length, d.signatures.map((r) => <SignatureCard key={r.id} r={r} extensyvId={extensyv.id} isOwner={isOwner} />), 'signatures')}
      {dlg === 'poll' && <PollDialog open onClose={() => setDlg(null)} extensyvId={extensyv.id} people={people} />}
      {dlg === 'course' && <CourseDialog open onClose={() => setDlg(null)} extensyvId={extensyv.id} people={others} />}
      {dlg === 'signature' && <SignatureDialog open onClose={() => setDlg(null)} extensyvId={extensyv.id} people={people} />}
    </div>
  )
}
/** What waits on me across the organization: ballots, courses, documents to sign, answers to grade. Shown on My work. */
export function FollowUpsWaiting() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['my-followups'], queryFn: api.myFollowups, refetchInterval: 30_000, retry: false })
  if (q.isPending || q.error || !q.data || q.data.count === 0) return null
  const d = q.data
  const row = (key: string, to: string, label: string, where: string) => (
    <li key={key} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
      <Link to={to} className="font-medium text-fg underline-offset-2 hover:underline">{label}</Link><span className="text-muted">{where}</span>
    </li>
  )
  return (
    <Panel className="mb-4" data-testid="followups-waiting">
      <PanelHeader title={t('followups.waiting.title')} />
      <ul className="divide-y divide-border">
        {d.polls.map((p) => row(`p${p.id}`, `/extensyvs/${p.extensyv_id}/followups`, t('followups.waiting.poll', { title: p.title }), p.extensyv_title))}
        {d.signatures.map((r) => row(`s${r.id}`, `/extensyvs/${r.extensyv_id}/followups`, t('followups.waiting.signature', { title: r.title }), r.extensyv_title))}
        {d.courses.map((c) => row(`c${c.id}`, `/extensyvs/${c.extensyv_id}/followups`, t('followups.waiting.course', { title: c.title }), c.extensyv_title))}
        {d.grading.map((g) => row(`g${g.id}`, `/extensyvs/${g.extensyv_id}/followups`, t('followups.waiting.grading', { count: g.count, title: g.title }), g.extensyv_title))}
      </ul>
    </Panel>
  )
}
