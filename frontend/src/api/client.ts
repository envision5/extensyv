import { useSyncExternalStore } from 'react'
import type {
  CardView, Decision, DecisionInput, LedgerEvent, MandateInput, Meenoe, MeenoeCreateInput, Message,
  Participant, SystemInfo, User, Violation, Authority,
} from '../types'

// ---- session: "who am I acting as" (simple session; real auth is out of scope for v0.1)
const KEY = 'meenoe.user'
const listeners = new Set<() => void>()
let current: string | null = typeof localStorage !== 'undefined' ? localStorage.getItem(KEY) : null

export function getUser(): string | null {
  return current
}
export function setUser(id: string | null): void {
  current = id
  if (id) localStorage.setItem(KEY, id)
  else localStorage.removeItem(KEY)
  listeners.forEach((l) => l())
}
export function useUserId(): string | null {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
    () => current,
  )
}

// ---- http
export class ApiError extends Error {
  status: number
  violations: Violation[]
  constructor(status: number, message: string, violations: Violation[] = []) {
    super(message)
    this.status = status
    this.violations = violations
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (current) headers['X-User-Id'] = current
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!res.ok) {
    let detail = res.statusText
    let violations: Violation[] = []
    try {
      const j = await res.json()
      violations = j.violations ?? []
      detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail, violations)
  }
  return (await res.json()) as T
}

const get = <T>(p: string) => request<T>('GET', p)
const post = <T>(p: string, b?: unknown) => request<T>('POST', p, b ?? {})
const put = <T>(p: string, b: unknown) => request<T>('PUT', p, b)

export const api = {
  system: () => get<SystemInfo>('/api/system'),
  users: () => get<User[]>('/api/users'),
  createUser: (u: { id: string; name: string; title?: string; roles?: string[] }) => post<User>('/api/users', u),

  meenoes: () => get<Meenoe[]>('/api/meenoes'),
  meenoe: (id: string) => get<Meenoe>(`/api/meenoes/${id}`),
  createMeenoe: (b: MeenoeCreateInput) => post<Meenoe>('/api/meenoes', b),
  invite: (id: string, user_id: string, authority_level: Authority) =>
    post<Meenoe>(`/api/meenoes/${id}/invite`, { user_id, authority_level }),
  lockAll: (id: string) => post<Meenoe>(`/api/meenoes/${id}/lock`),
  start: (id: string) => post<Meenoe>(`/api/meenoes/${id}/start`),
  freeze: (id: string, userId: string) => post<Meenoe>(`/api/meenoes/${id}/agents/${userId}/freeze`),
  unfreeze: (id: string, userId: string) => post<Meenoe>(`/api/meenoes/${id}/agents/${userId}/unfreeze`),

  myMandate: (id: string) => get<Participant>(`/api/meenoes/${id}/mandates/me`),
  saveMandate: (id: string, m: MandateInput) => put<Participant>(`/api/meenoes/${id}/mandates/me`, m),
  lockMandate: (id: string) => post<Participant>(`/api/meenoes/${id}/mandates/me/lock`),

  decisions: (meenoeId: string) => get<Decision[]>(`/api/meenoes/${meenoeId}/decisions`),
  createDecision: (meenoeId: string, d: DecisionInput) => post<Decision>(`/api/meenoes/${meenoeId}/decisions`, d),
  decision: (id: string) => get<Decision>(`/api/decisions/${id}`),
  messages: (decisionId: string) => get<Message[]>(`/api/decisions/${decisionId}/messages`),
  say: (decisionId: string, content: string) => post<Message>(`/api/decisions/${decisionId}/messages`, { content }),
  takeover: (decisionId: string) => post<Decision>(`/api/decisions/${decisionId}/takeover`),
  resume: (decisionId: string) => post<Decision>(`/api/decisions/${decisionId}/resume`),
  decide: (decisionId: string, option_id: string, note?: string) =>
    post<Decision>(`/api/decisions/${decisionId}/decide`, { option_id, note }),
  signoff: (decisionId: string, role: string, note = '') =>
    post<{ id: string }>(`/api/decisions/${decisionId}/signoffs`, { role, note }),

  cards: (status?: 'pending' | 'answered' | 'superseded') =>
    get<CardView[]>(`/api/cards${status ? `?status=${status}` : ''}`),
  card: (id: string) => get<CardView>(`/api/cards/${id}`),
  respond: (id: string, response: 'approve' | 'object' | 'takeover', option_id?: string, note?: string) =>
    post<CardView>(`/api/cards/${id}/respond`, { response, option_id, note }),

  ledger: (meenoeId?: string) => get<LedgerEvent[]>(meenoeId ? `/api/meenoes/${meenoeId}/ledger` : '/api/ledger'),
  verifyLedger: (meenoeId: string) =>
    get<{ ok: boolean; events: number; broken_at: string | null }>(`/api/meenoes/${meenoeId}/ledger/verify`),
}
