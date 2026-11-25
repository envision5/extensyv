import type { CardView, Meenoe } from '../types'
import { relTime, type Tone } from './format'

export interface NextStep { text: string; tone: Tone; needsMe: boolean; to?: string }

/** What this Meenoe needs from me next, in a few words, and whether it is waiting on me. */
export function nextStep(m: Meenoe, me: string, cards: CardView[]): NextStep {
  const waiting = cards.filter((c) => c.meenoe_id === m.id)
  if (waiting.length) {
    return {
      text: waiting.length === 1 ? 'Decide on a card' : `Decide on ${waiting.length} cards`, tone: 'warning', needsMe: true,
      to: `/inbox?item=card-${waiting[0].id}`,
    }
  }
  const mine = m.participants.find((p) => p.user_id === me)
  const locked = m.participants.filter((p) => p.locked).length
  switch (m.status) {
    case 'setup':
      if (mine && !mine.locked && mine.authority_level !== 'informed') {
        return { text: mine.configured ? 'Lock your mandate' : 'Write your mandate', tone: 'warning', needsMe: true, to: `/meenoes/${m.id}/mandate` }
      }
      if (m.owner_id === me && locked === m.participants.length) return { text: 'Ready to start', tone: 'neutral', needsMe: true, to: `/meenoes/${m.id}` }
      return { text: `Waiting on mandates · ${locked}/${m.participants.length}`, tone: 'neutral', needsMe: false }
    case 'locked':
      return m.owner_id === me
        ? { text: 'Ready to start', tone: 'neutral', needsMe: true, to: `/meenoes/${m.id}` }
        : { text: `Starts ${relTime(m.start_time)}`, tone: 'neutral', needsMe: false }
    case 'running':
      return { text: 'Agents deliberating', tone: 'info', needsMe: false, to: `/meenoes/${m.id}/room` }
    case 'closed':
      return { text: 'Nothing — closed', tone: 'neutral', needsMe: false }
  }
}

/** When a Meenoe happens, worded for its state: a running Meenoe started early is not "in 29 min". */
export function whenLabel(m: Meenoe, now: number = Date.now()): { text: string; iso: string } {
  const future = new Date(m.start_time).getTime() > now
  if (m.status === 'setup' || m.status === 'locked') return { text: future ? `Starts ${relTime(m.start_time)}` : 'Starting now', iso: m.start_time }
  if (m.status === 'running') return { text: future ? 'Started early' : `Started ${relTime(m.start_time)}`, iso: m.start_time }
  return { text: 'Closed', iso: m.start_time }
}

export const decidedCount = (m: Meenoe) => m.decision_summaries.filter((d) => d.status === 'decided' || d.status === 'failed').length
