import type { TFunction } from 'i18next'
import type { Tally, VoteRule } from '../types'

/** Mirrors backend/app/services/governance.py. */
export const DEFAULT_SUPERMAJORITY = 2 / 3
export const VOTE_RULES: VoteRule[] = ['single', 'majority', 'supermajority', 'unanimous', 'approvers', 'consent']

export interface RuleSpec {
  rule: VoteRule
  /** supermajority share, 0.5 < t <= 1 */
  threshold?: number | null
  /** the voter roll (names); empty means every participant who is not informed */
  voters: string[]
  approvers?: string[]
  vetoes?: string[]
  /** <= 1: a share of the roll; > 1: a head count */
  quorum?: number | null
  notice_hours?: number
  decider?: string
}

/** How many approvals of `n` votes pass the rule when everyone votes (abstentions aside). */
export function approvalsNeeded(rule: VoteRule, n: number, threshold?: number | null): number {
  if (n <= 0) return 0
  if (rule === 'majority') return Math.floor(n / 2) + 1
  if (rule === 'supermajority') return Math.ceil((threshold ?? DEFAULT_SUPERMAJORITY) * n - 1e-9)
  if (rule === 'unanimous') return n
  return 0
}

/** The head count a quorum asks for (governance.quorum_needed). */
export function quorumNeeded(quorum: number | null | undefined, n: number): number {
  if (quorum == null) return 0
  return quorum <= 1 ? Math.ceil(quorum * n - 1e-9) : Math.trunc(quorum)
}

const list = (names: string[], t: TFunction) =>
  names.length <= 1 ? names.join('') : `${names.slice(0, -1).join(', ')} ${t('governance.and')} ${names[names.length - 1]}`

/** The rule in plain language: "Passes when 2 of 3 voters approve the same option…". */
export function ruleSummary(s: RuleSpec, t: TFunction): string {
  const roll = Array.from(new Set([...(s.voters ?? []), ...(s.approvers ?? []), ...(s.vetoes ?? [])]))
  const n = roll.length
  const parts: string[] = []
  switch (s.rule) {
    case 'single':
      parts.push(t('governance.summary.single', { decider: s.decider || t('governance.theDecider') }))
      break
    case 'majority':
      parts.push(n ? t('governance.summary.majority', { need: approvalsNeeded('majority', n), n }) : t('governance.summary.majorityAll'))
      break
    case 'supermajority': {
      const share = s.threshold ?? DEFAULT_SUPERMAJORITY
      const pct = Math.round(share * 1000) / 10
      parts.push(n
        ? t('governance.summary.supermajority', { need: approvalsNeeded('supermajority', n, share), n, pct })
        : t('governance.summary.supermajorityAll', { pct }))
      break
    }
    case 'unanimous':
      parts.push(n ? t('governance.summary.unanimous', { n }) : t('governance.summary.unanimousAll'))
      break
    case 'approvers':
      parts.push(s.approvers?.length
        ? t('governance.summary.approvers', { names: list(s.approvers, t), count: s.approvers.length })
        : t('governance.summary.approversNone'))
      break
    case 'consent':
      parts.push(t('governance.summary.consent'))
      break
  }
  if (s.rule !== 'single') {
    if (s.vetoes?.length) parts.push(t('governance.summary.veto', { names: list(s.vetoes, t), count: s.vetoes.length }))
    if (s.quorum != null && s.quorum > 0) {
      parts.push(n
        ? t('governance.summary.quorum', { count: quorumNeeded(s.quorum, n) })
        : s.quorum <= 1 ? t('governance.summary.quorumShare', { pct: Math.round(s.quorum * 100) }) : t('governance.summary.quorum', { count: Math.trunc(s.quorum) }))
    }
    if (s.notice_hours) parts.push(t('governance.summary.notice', { count: s.notice_hours }))
  }
  return parts.join(' ')
}

/** The tally as numbers for the bar: one segment per option with approvals, then against, abstain, not yet voted. */
export function tallySegments(t: Tally, labels: Record<string, string>) {
  const options = Object.entries(t.approve_by_option)
    .map(([id, n]) => ({ id, label: labels[id] ?? id, n }))
    .sort((a, b) => b.n - a.n)
  const remaining = Math.max(0, t.eligible - t.cast)
  return { options, reject: t.reject, abstain: t.abstain, remaining, total: Math.max(t.eligible, 1) }
}
