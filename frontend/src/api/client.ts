import { useQuery } from '@tanstack/react-query'
import type {
  ActionItem, CheckIn, LibraryDocument, TrustMe, TrustOrg, TrustPending,
  AuditEvent, AuthConfig, CardView, ChainCheck, Decision, DecisionInput, DevUser, DirectoryUser, LedgerEvent,
  LlmConfig, LlmConfigInput, MandateInput, Me, Meenoe, MeenoeCreateInput, Member, Message, NewScimToken, NewWebhook, Org,
  OrgRole, OrgSettings, Participant, ScimToken, SessionInfo, SystemInfo, Usage, Violation, Authority, WebhookDelivery,
  WebhookInput, WebhookList,
} from '../types'

// ---- session: the backend holds it in an HttpOnly cookie; we only keep the CSRF token it hands us via /api/me
let csrfToken: string | null = null
export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Browser navigation, behind an object so tests can replace it. */
export const browser = {
  go: (url: string) => window.location.assign(url),
}

/** Only same-site paths are valid return targets ("//evil.example" is not a path). */
export function safeReturnTo(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) return '/'
  return raw
}

export function loginUrl(returnTo = location.pathname + location.search): string {
  return `/login?return_to=${encodeURIComponent(safeReturnTo(returnTo))}`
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
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken
  const res = await fetch(path, {
    method, headers, credentials: 'same-origin', body: body === undefined ? undefined : JSON.stringify(body),
  })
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
    // The session ended (expired, revoked, deactivated): sign in again and come back here.
    // /api/me reports 401 to the auth gate instead, and /auth/* are the sign-in endpoints themselves.
    if (res.status === 401 && path.startsWith('/api/') && path !== '/api/me' && location.pathname !== '/login') {
      csrfToken = null
      browser.go(loginUrl())
    }
    throw new ApiError(res.status, detail, violations)
  }
  return (await res.json()) as T
}

const get = <T>(p: string) => request<T>('GET', p)
const post = <T>(p: string, b?: unknown) => request<T>('POST', p, b ?? {})
const put = <T>(p: string, b: unknown) => request<T>('PUT', p, b)
const patch = <T>(p: string, b: unknown) => request<T>('PATCH', p, b)
const del = <T>(p: string) => request<T>('DELETE', p)
const qs = (params: Record<string, string | number | undefined | null>) => {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

export const api = {
  // auth
  authConfig: () => get<AuthConfig>('/auth/config'),
  devUsers: () => get<DevUser[]>('/auth/dev-users'),
  devLogin: (email: string) => post<{ ok: boolean }>('/auth/dev-login', { email }),
  ssoLoginUrl: (returnTo: string, loginHint?: string) =>
    `/auth/login${qs({ return_to: safeReturnTo(returnTo), login_hint: loginHint?.trim() || undefined })}`,
  logout: () => post<{ ok: boolean; logout_url: string | null }>('/auth/logout'),
  me: async () => {
    const me = await get<Me>('/api/me')
    setCsrfToken(me.csrf_token)
    return me
  },
  switchOrg: (org_id: string) => post<{ ok: boolean }>('/api/me/org', { org_id }),
  mySessions: () => get<SessionInfo[]>('/api/me/sessions'),
  revokeOtherSessions: () => post<{ revoked: number }>('/api/me/sessions/revoke-others'),
  myExportUrl: '/api/me/export',
  // organization admin
  org: () => get<Org>('/api/org'),
  updateOrgSettings: (s: OrgSettings) => patch<Org>('/api/org/settings', s),
  members: () => get<Member[]>('/api/org/members'),
  inviteMember: (m: { email: string; name?: string; role: OrgRole; functional_roles: string[] }) =>
    post<Member>('/api/org/members', m),
  updateMember: (userId: string, m: { role?: OrgRole; functional_roles?: string[] }) =>
    patch<Member>(`/api/org/members/${encodeURIComponent(userId)}`, m),
  deactivateMember: (userId: string) => post<Member>(`/api/org/members/${encodeURIComponent(userId)}/deactivate`),
  reactivateMember: (userId: string) => post<Member>(`/api/org/members/${encodeURIComponent(userId)}/reactivate`),
  eraseMember: (userId: string) => post<unknown>(`/api/org/members/${encodeURIComponent(userId)}/erase`),
  scimTokens: () => get<ScimToken[]>('/api/org/scim-tokens'),
  createScimToken: (name: string) => post<NewScimToken>('/api/org/scim-tokens', { name }),
  revokeScimToken: (id: string) => del<ScimToken>(`/api/org/scim-tokens/${encodeURIComponent(id)}`),
  audit: (event_type?: string, limit?: number) => get<AuditEvent[]>(`/api/org/audit${qs({ event_type, limit })}`),
  verifyAudit: () => get<ChainCheck>('/api/org/audit/verify'),
  usage: () => get<Usage>('/api/org/usage'),
  llmConfig: () => get<LlmConfig>('/api/org/llm'),
  saveLlmConfig: (c: LlmConfigInput) => put<LlmConfig>('/api/org/llm', c),
  resetLlmConfig: () => del<LlmConfig>('/api/org/llm'),
  webhooks: () => get<WebhookList>('/api/org/webhooks'),
  createWebhook: (w: WebhookInput) => post<NewWebhook>('/api/org/webhooks', w),
  deleteWebhook: (id: string) => del<{ ok: boolean }>(`/api/org/webhooks/${encodeURIComponent(id)}`),
  testWebhook: (id: string) => post<{ queued: number }>(`/api/org/webhooks/${encodeURIComponent(id)}/test`),
  webhookDeliveries: (id: string) => get<WebhookDelivery[]>(`/api/org/webhooks/${encodeURIComponent(id)}/deliveries`),
  // the app
  system: () => get<SystemInfo>('/api/system'),
  users: () => get<DirectoryUser[]>('/api/users'),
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
  verifyLedger: (meenoeId: string) => get<ChainCheck>(`/api/meenoes/${meenoeId}/ledger/verify`),
  ledgerExportUrl: (meenoeId: string) => `/api/meenoes/${meenoeId}/ledger/export`,
  // work waiting for the person (newer endpoints: callers treat 404 as "not on this server")
  checkins: (status?: 'pending' | 'answered') => get<CheckIn[]>(`/api/checkins${qs({ status })}`),
  answerCheckin: (id: string, answer: string) => post<CheckIn>(`/api/checkins/${encodeURIComponent(id)}/answer`, { answer }),
  actionItems: (p: { mine?: boolean; status?: string } = {}) =>
    get<ActionItem[]>(`/api/action-items${qs({ mine: p.mine ? 'true' : undefined, status: p.status })}`),
  updateActionItem: (id: string, b: { status?: ActionItem['status'] }) =>
    patch<ActionItem>(`/api/action-items/${encodeURIComponent(id)}`, b),
  trustPending: () => get<TrustPending>('/api/trust/pending'),
  rate: (decision_id: string, score: number, note?: string) =>
    post<unknown>('/api/trust/ratings', { decision_id, score, note: note || undefined }),
  trustMe: () => get<TrustMe>('/api/trust/me'),
  trustOrg: () => get<TrustOrg>('/api/trust/org'),
  libraryDocuments: () => get<LibraryDocument[]>('/api/library/documents'),
  documentDownloadUrl: (id: string) => `/api/documents/${encodeURIComponent(id)}/download`,
}

/** The endpoint does not exist on this server (yet): hide the block that needs it. */
export const isMissing = (e: unknown) => e instanceof ApiError && (e.status === 404 || e.status === 405 || e.status === 501)

/** Query options for optional endpoints: no retries on 404, and the error is kept for isMissing(). */
export const optional = { retry: (n: number, e: unknown) => !isMissing(e) && n < 1 }

// ---- the signed-in person
export function useMe() {
  return useQuery({ queryKey: ['me'], queryFn: api.me, retry: false, staleTime: 60_000 })
}

/** The signed-in user's id. Only valid behind the auth gate, which guarantees /api/me has loaded. */
export function useMyId(): string {
  return useMe().data?.user.id ?? ''
}

export const isAdminRole = (role?: OrgRole) => role === 'owner' || role === 'admin'
export const canAuditRole = (role?: OrgRole) => isAdminRole(role) || role === 'auditor'
/** Auditors read; guests only take part in the Meenoes they were invited to. */
export const canCreateRole = (role?: OrgRole) => !!role && role !== 'auditor' && role !== 'guest'
export const isGuestRole = (role?: OrgRole) => role === 'guest'
