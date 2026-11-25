import { useQuery } from '@tanstack/react-query'
import { api, canAuditRole, isMissing, optional, useMe } from './client'
import { usePollWhenOffline } from './live'

/** Shared queries, so the sidebar, the top bar, Home and the Inbox read one cache. */

export function useMeenoes() {
  const me = useMe().data
  const poll = usePollWhenOffline()
  return useQuery({ queryKey: ['meenoes', me?.user.id, me?.org.id], queryFn: api.meenoes, refetchInterval: poll, enabled: !!me })
}

export function usePendingCards() {
  const poll = usePollWhenOffline()
  return useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
}

export function useAnsweredCards(enabled = true) {
  const poll = usePollWhenOffline()
  return useQuery({ queryKey: ['cards', 'answered'], queryFn: () => api.cards('answered'), refetchInterval: poll, enabled })
}

/** Agent check-ins waiting for me. Hidden (data undefined, missing true) on servers without the endpoint. */
export function usePendingCheckins() {
  const poll = usePollWhenOffline()
  const q = useQuery({ queryKey: ['checkins', 'pending'], queryFn: () => api.checkins('pending'), refetchInterval: poll, ...optional })
  return { ...q, missing: isMissing(q.error) }
}

export function useAnsweredCheckins(enabled = true) {
  const q = useQuery({ queryKey: ['checkins', 'answered'], queryFn: () => api.checkins('answered'), enabled, ...optional })
  return { ...q, missing: isMissing(q.error) }
}

export function useMyActionItems(status: string | undefined = 'open') {
  const q = useQuery({ queryKey: ['action-items', 'mine', status ?? 'all'], queryFn: () => api.actionItems({ mine: true, status }), ...optional })
  return { ...q, missing: isMissing(q.error) }
}

export function useTrustPending() {
  const q = useQuery({ queryKey: ['trust', 'pending'], queryFn: api.trustPending, ...optional })
  return { ...q, missing: isMissing(q.error) }
}

export function useTrustMe() {
  const q = useQuery({ queryKey: ['trust', 'me'], queryFn: api.trustMe, staleTime: 60_000, ...optional })
  return { ...q, missing: isMissing(q.error) }
}

/** Organization-wide outcomes; admins and auditors only. */
export function useTrustOrg() {
  const role = useMe().data?.membership.role
  const q = useQuery({
    queryKey: ['trust', 'org'], queryFn: api.trustOrg, staleTime: 60_000, enabled: canAuditRole(role),
    retry: (n: number, e: unknown) => !isMissing(e) && !(e as { status?: number })?.status && n < 1,
  })
  return { ...q, missing: isMissing(q.error) || !canAuditRole(role) }
}

/** Cards and check-ins waiting for me: the Inbox badge. */
export function useInboxCount(): number {
  const cards = usePendingCards().data?.length ?? 0
  const checkins = usePendingCheckins().data?.filter((c) => c.status === 'pending' || c.status === 'defaulted').length ?? 0
  return cards + checkins
}

const ym = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`

/** Hours returned this month and last, plus the monthly series, from whichever trust summary this person can read. */
export function useTimeReturned(): { thisMonth: number; lastMonth: number | null; series: number[] } | null {
  const org = useTrustOrg()
  const me = useTrustMe()
  const trend = org.data?.trend ?? me.data?.trend
  const total = org.data?.hours_returned ?? me.data?.hours_returned
  if (total == null && !trend?.length) return null
  const now = new Date()
  const cur = ym(now)
  const prev = ym(new Date(now.getFullYear(), now.getMonth() - 1, 1))
  const points = trend ?? []
  const at = (k: string) => points.find((p) => p.month === k)?.hours_returned
  const thisMonth = at(cur) ?? (points.length ? 0 : total ?? 0)
  const lastMonth = points.length ? at(prev) ?? 0 : null
  const series = points.slice(-6).map((p) => p.hours_returned ?? 0)
  return { thisMonth, lastMonth, series }
}
