import i18n from '../i18n'
import type { CardView, Extensyv } from '../types'
import { relTime, type Tone } from './format'

const t = (k: string, o: Record<string, unknown> = {}) => i18n.t(k, o)
const DECISION_FORMATS = ['decision', 'governance', 'incident']
export const isDecisionFormat = (m: Pick<Extensyv, 'format'>) => DECISION_FORMATS.includes(m.format ?? 'decision')

export interface NextStep { text: string; tone: Tone; needsMe: boolean; to?: string }

/** What this Extensyv needs from me next, in a few words, and whether it is waiting on me. */
export function nextStep(m: Extensyv, me: string, cards: CardView[]): NextStep {
  const waiting = cards.filter((c) => c.extensyv_id === m.id)
  if (waiting.length) {
    return { text: t('next.decideCards', { count: waiting.length }), tone: 'warning', needsMe: true, to: `/inbox?item=card-${waiting[0].id}` }
  }
  const mine = m.participants.find((p) => p.user_id === me)
  const locked = m.participants.filter((p) => p.locked).length
  switch (m.status) {
    case 'setup':
      if (mine && !mine.locked && mine.authority_level !== 'informed') {
        return { text: mine.configured ? t('next.lockMandate') : t('next.writeMandate'), tone: 'warning', needsMe: true, to: `/extensyvs/${m.id}/mandate` }
      }
      if (m.owner_id === me && locked === m.participants.length) return { text: t('next.ready'), tone: 'neutral', needsMe: true, to: `/extensyvs/${m.id}` }
      return { text: t('next.waitingMandates', { locked, total: m.participants.length }), tone: 'neutral', needsMe: false }
    case 'locked':
      return m.owner_id === me
        ? { text: t('next.ready'), tone: 'neutral', needsMe: true, to: `/extensyvs/${m.id}` }
        : { text: t('next.starts', { when: relTime(m.start_time) }), tone: 'neutral', needsMe: false }
    case 'running':
      if (!isDecisionFormat(m)) {
        if (m.outcome_status === 'draft' && m.owner_id === me) return { text: t('next.reviewOutcome'), tone: 'warning', needsMe: true, to: `/extensyvs/${m.id}/outcome` }
        return { text: m.outcome_status === 'draft' ? t('next.outcomeReady') : t('next.agentsWorking'), tone: 'info', needsMe: false, to: `/extensyvs/${m.id}/outcome` }
      }
      return { text: t('next.deliberating'), tone: 'info', needsMe: false, to: `/extensyvs/${m.id}/room` }
    case 'closed':
      return { text: t('next.closed'), tone: 'neutral', needsMe: false }
  }
}

/** When an Extensyv happens, worded for its state: a running Extensyv started early is not "in 29 min". */
export function whenLabel(m: Extensyv, now: number = Date.now()): { text: string; iso: string } {
  const future = new Date(m.start_time).getTime() > now
  if (m.status === 'setup' || m.status === 'locked') return { text: future ? t('next.starts', { when: relTime(m.start_time) }) : t('next.startingNow'), iso: m.start_time }
  if (m.status === 'running') return { text: future ? t('next.startedEarly') : t('next.started', { when: relTime(m.start_time) }), iso: m.start_time }
  return { text: t('status.extensyv.closed'), iso: m.start_time }
}

export const decidedCount = (m: Extensyv) => m.decision_summaries.filter((d) => d.status === 'decided' || d.status === 'failed').length
