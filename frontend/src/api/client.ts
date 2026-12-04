import { useQuery } from '@tanstack/react-query'
import i18n from '../i18n'
import type {
  ActionItem, CheckIn, LibraryDocument, TrustMe, TrustOrg, TrustPending,
  AuditEvent, AuthConfig, CardAsk, CardView, ChainCheck, Decision, DecisionInput, DevUser, DirectoryUser, LedgerEvent,
  LlmConfig, LlmConfigInput, MandateInput, Me, Extensyv, ExtensyvCreateInput, Member, Message, NewScimToken, NewWebhook, Org,
  OrgRole, OrgSettings, Participant, PreviousMandate, ScimToken, SessionInfo, SystemInfo, Usage, Violation, Authority,
  WebhookDelivery,
  WebhookInput, WebhookList, FormatSpec, FormatView, OutcomeView, PromoteInput, Promotion, ActionItemInput, ActionItemPatch,
  FormatEntry, VoteChoice, VotesView, Tally, DocumentPreview, SearchHit, ExtensyvCheckins, MandateAmend, Guest, GuestInvite,
  TrustSuggestions, IntegrationsView, IntegrationSettings, IntegrationSettingsInput, IntegrationJob, ProviderConnection, ProviderId,
  CalendarEvent, CalendarDraft, DriveFile, ImportResult, ReservedEntry, ReservedView,
  Flow, FlowInsights, FlowsWaiting, LadderMap, LadderPreviewStep, NotificationChannel, NotificationChannelKind,
  NotificationPrefs, NotificationsOverview, Ping, PrepChatResult, PrepMode, PrepReadback, PrepSession, VoiceTurn,
  RecurrencePreview, RecurrenceRule, SeriesRow, SetupDraft, TemplateRow, ShadowComparison, ShadowView, TypeInsights,
  AiCheck, AiSettings, AiSettingsInput, AppSettingRow,
  Certificate, Course, CourseInput, ExtensyvFollowups, MyFollowups, Poll, PollInput, QuestionInput, SignatureCheck, SignatureInput,
  SignatureRequest,
  CatalogModel, DiscoveredModel, ModelItemInput, ProviderInput, ProviderRow, SelectableModel,
} from '../types'

// ---- session: the backend holds it in an HttpOnly cookie; we only keep the CSRF token it hands us via /api/me
let csrfToken: string | null = null
export const getCsrfToken = () => csrfToken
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
  // fetch rejects (with a bare "Failed to fetch") when the server cannot be reached at all
  const res = await fetch(path, {
    method, headers, credentials: 'same-origin', body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => { throw new ApiError(0, i18n.t('common.unreachable')) })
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
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

async function postForm<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(path, { method: 'POST', headers: csrfToken ? { 'X-CSRF-Token': csrfToken } : {}, credentials: 'same-origin', body: form })
  if (!res.ok) {
    let detail = res.statusText
    try { const j = await res.json(); detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j) } catch { /* not json */ }
    throw new ApiError(res.status, detail)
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
  extensyvs: () => get<Extensyv[]>('/api/extensyvs'),
  extensyv: (id: string) => get<Extensyv>(`/api/extensyvs/${id}`),
  createExtensyv: (b: ExtensyvCreateInput) => post<Extensyv>('/api/extensyvs', b),
  invite: (id: string, user_id: string, authority_level: Authority) =>
    post<Extensyv>(`/api/extensyvs/${id}/invite`, { user_id, authority_level }),
  lockAll: (id: string) => post<Extensyv>(`/api/extensyvs/${id}/lock`),
  start: (id: string) => post<Extensyv>(`/api/extensyvs/${id}/start`),
  requestLive: (id: string, decisionId: string | null, reason: string) =>
    post<{ suggested_minutes: number; attendee_ids: string[] }>(`/api/extensyvs/${id}/live`, { decision_id: decisionId, reason }),
  freeze: (id: string, userId: string) => post<Extensyv>(`/api/extensyvs/${id}/agents/${userId}/freeze`),
  unfreeze: (id: string, userId: string) => post<Extensyv>(`/api/extensyvs/${id}/agents/${userId}/unfreeze`),
  myMandate: (id: string) => get<Participant>(`/api/extensyvs/${id}/mandates/me`),
  previousMandate: (id: string) => get<PreviousMandate>(`/api/extensyvs/${id}/mandates/me/previous`),
  saveMandate: (id: string, m: MandateInput) => put<Participant>(`/api/extensyvs/${id}/mandates/me`, m),
  lockMandate: (id: string) => post<Participant>(`/api/extensyvs/${id}/mandates/me/lock`),
  decisions: (extensyvId: string) => get<Decision[]>(`/api/extensyvs/${extensyvId}/decisions`),
  createDecision: (extensyvId: string, d: DecisionInput) => post<Decision>(`/api/extensyvs/${extensyvId}/decisions`, d),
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
  // the clerk: ask the record about this card before answering it (read-only, private to the asker)
  cardAsk: (id: string) => get<CardAsk>(`/api/cards/${id}/ask`),
  askClerk: (id: string, message: string) => post<CardAsk>(`/api/cards/${id}/ask`, { message }),
  clearAsk: (id: string) => del<CardAsk>(`/api/cards/${id}/ask`),
  ledger: (extensyvId?: string) => get<LedgerEvent[]>(extensyvId ? `/api/extensyvs/${extensyvId}/ledger` : '/api/ledger'),
  verifyLedger: (extensyvId: string) => get<ChainCheck>(`/api/extensyvs/${extensyvId}/ledger/verify`),
  ledgerExportUrl: (extensyvId: string) => `/api/extensyvs/${extensyvId}/ledger/export`,
  // work waiting for the person (newer endpoints: callers treat 404 as "not on this server")
  checkins: (status?: 'pending' | 'answered') => get<CheckIn[]>(`/api/checkins${qs({ status })}`),
  answerCheckin: (id: string, answer: string) => post<CheckIn>(`/api/checkins/${encodeURIComponent(id)}/answer`, { answer }),
  actionItems: (p: { mine?: boolean; status?: string } = {}) =>
    get<ActionItem[]>(`/api/action-items${qs({ mine: p.mine ? 'true' : undefined, status: p.status })}`),
  updateActionItem: (id: string, b: ActionItemPatch) =>
    patch<ActionItem>(`/api/action-items/${encodeURIComponent(id)}`, b),
  trustPending: () => get<TrustPending>('/api/trust/pending'),
  rate: (decision_id: string, score: number, note?: string) =>
    post<unknown>('/api/trust/ratings', { decision_id, score, note: note || undefined }),
  trustMe: () => get<TrustMe>('/api/trust/me'),
  trustOrg: () => get<TrustOrg>('/api/trust/org'),
  libraryDocuments: () => get<LibraryDocument[]>('/api/library/documents'),
  documentDownloadUrl: (id: string) => `/api/documents/${encodeURIComponent(id)}/download`,
  // meeting formats
  formats: () => get<FormatSpec[]>('/api/formats'),
  formatView: (id: string) => get<FormatView>(`/api/extensyvs/${id}/format`),
  outcome: (id: string) => get<OutcomeView>(`/api/extensyvs/${id}/outcome`),
  runFormat: (id: string) => post<{ state: string }>(`/api/extensyvs/${id}/format/run`),
  // `queued`: a pass was already running when this landed, so it will be folded in when that pass ends
  postUpdate: (id: string, text: string, blockers: string[] = []) =>
    post<FormatEntry & { queued?: boolean }>(`/api/extensyvs/${id}/updates`, { text, blockers }),
  answerQuestion: (id: string, question_id: string, answer: string) => post<OutcomeView>(`/api/extensyvs/${id}/answers`, { question_id, answer }),
  acknowledge: (id: string, status: 'understood' | 'disagree', note = '') => post<OutcomeView>(`/api/extensyvs/${id}/acknowledge`, { status, note }),
  approveOutcome: (id: string, note = '') => post<OutcomeView>(`/api/extensyvs/${id}/outcome/approve`, { note }),
  promoteOutcome: (id: string, b: PromoteInput) =>
    post<Promotion & { decision: Decision | null }>(`/api/extensyvs/${id}/outcome/promote`, b),
  recordNotes: (id: string, notes: string, action_items: ActionItemInput[]) =>
    post<OutcomeView>(`/api/extensyvs/${id}/notes`, { notes, action_items }),
  extensyvActionItems: (id: string, status?: string) => get<ActionItem[]>(`/api/extensyvs/${id}/action-items${qs({ status })}`),
  createActionItem: (id: string, b: ActionItemInput) => post<ActionItem>(`/api/extensyvs/${id}/action-items`, b),
  // governance
  vote: (decisionId: string, choice: VoteChoice, option_id?: string | null, note?: string) =>
    post<Tally>(`/api/decisions/${decisionId}/votes`, { choice, option_id: option_id ?? undefined, note: note || undefined }),
  votes: (decisionId: string) => get<VotesView>(`/api/decisions/${decisionId}/votes`),
  minutesUrl: (extensyvId: string, format: 'pdf' | 'html') => `/api/extensyvs/${extensyvId}/minutes?format=${format}`,
  resolutionUrl: (decisionId: string, format: 'pdf' | 'html') => `/api/decisions/${decisionId}/resolution?format=${format}`,
  // documents and check-ins
  extensyvDocuments: (id: string) => get<LibraryDocument[]>(`/api/extensyvs/${id}/documents`),
  document: (id: string) => get<DocumentPreview>(`/api/documents/${encodeURIComponent(id)}`),
  deleteDocument: (id: string) => del<void>(`/api/documents/${encodeURIComponent(id)}`),
  searchDocuments: (q: string, extensyv_id?: string) => post<{ results: SearchHit[] }>('/api/documents/search', { q, extensyv_id }),
  extensyvCheckins: (id: string) => get<ExtensyvCheckins>(`/api/extensyvs/${id}/checkins`),
  amendMandate: (id: string, b: MandateAmend) => patch<Participant>(`/api/extensyvs/${id}/mandates/me/amend`, b),
  // guests and magic links
  guests: (id: string) => get<Guest[]>(`/api/extensyvs/${id}/guests`),
  inviteGuest: (id: string, b: GuestInvite) => post<Guest>(`/api/extensyvs/${id}/guests`, b),
  revokeGuest: (id: string, userId: string) => del<Guest>(`/api/extensyvs/${id}/guests/${encodeURIComponent(userId)}`),
  resendGuestLink: (id: string, userId: string) => post<{ ok: boolean }>(`/api/extensyvs/${id}/guests/${encodeURIComponent(userId)}/link`),
  requestMagicLink: (email: string) => post<{ ok: boolean }>('/auth/magic/request', { email }),
  // trust
  followUp: (decision_id: string, score: number) => post<unknown>(`/api/trust/ratings/${encodeURIComponent(decision_id)}/follow-up`, { score }),
  trustSuggestions: () => get<TrustSuggestions>('/api/trust/suggestions'),
  // integrations
  integrations: () => get<IntegrationsView>('/api/integrations'),
  saveIntegrationSettings: (b: IntegrationSettingsInput) => put<IntegrationSettings>('/api/integrations/settings', b),
  integrationJobs: (status?: string) => get<IntegrationJob[]>(`/api/integrations/jobs${qs({ status })}`),
  connectIntegration: (provider: ProviderId, b: { return_to?: string; tenant_id?: string; app_id?: string; app_password?: string }) =>
    post<{ authorize_url: string | null; connection?: ProviderConnection }>(`/api/integrations/${provider}/connect`, b),
  disconnectIntegration: (provider: ProviderId) => del<{ ok: boolean; removed: boolean }>(`/api/integrations/${provider}`),
  myIntegrations: () => get<ProviderConnection[]>('/api/me/integrations'),
  connectMine: (provider: 'google' | 'microsoft', return_to: string, mail = false) =>
    post<{ authorize_url: string }>(`/api/me/integrations/${provider}`, { return_to, mail }),
  disconnectMine: (provider: 'google' | 'microsoft') => del<{ ok: boolean }>(`/api/me/integrations/${provider}`),
  calendarUpcoming: () => get<CalendarEvent[]>('/api/integrations/calendar/upcoming'),
  calendarConvert: (provider: 'google' | 'microsoft', event_id: string) =>
    post<CalendarDraft>('/api/integrations/calendar/convert', { provider, event_id }),
  driveFiles: (provider: 'google' | 'microsoft', q?: string) => get<DriveFile[]>(`/api/integrations/files${qs({ provider, q })}`),
  // models, voice and the other numbers an organization can tune
  aiSettings: () => get<AiSettings>('/api/org/ai'),
  saveAiSettings: (b: AiSettingsInput) => put<AiSettings>('/api/org/ai', b),
  checkLlm: (station: string) => post<AiCheck>('/api/org/ai/check/llm', { station }),
  checkSpeech: (which: 'stt' | 'tts') => post<AiCheck>(`/api/org/ai/check/speech/${which}`),
  appSettings: () => get<AppSettingRow[]>('/api/org/app-settings'),
  providers: () => get<ProviderRow[]>('/api/org/ai/providers'),
  addProvider: (b: ProviderInput) => post<ProviderRow>('/api/org/ai/providers', b),
  patchProvider: (id: string, b: { name?: string; base_url?: string; enabled?: boolean; api_key?: string }) => patch<ProviderRow>(`/api/org/ai/providers/${id}`, b),
  deleteProvider: (id: string) => del<void>(`/api/org/ai/providers/${id}`),
  discoverModels: (id: string) => post<DiscoveredModel[]>(`/api/org/ai/providers/${id}/discover`),
  catalog: () => get<CatalogModel[]>('/api/org/ai/models'),
  addModels: (provider_id: string, models: ModelItemInput[]) => post<CatalogModel[]>('/api/org/ai/models', { provider_id, models }),
  patchModel: (id: string, b: { label?: string; enabled?: boolean; user_selectable?: boolean; options?: { language?: string; voice?: string } }) => patch<CatalogModel[]>(`/api/org/ai/models/${id}`, b),
  deleteModel: (id: string) => del<void>(`/api/org/ai/models/${id}`),
  checkModel: (id: string) => post<AiCheck>(`/api/org/ai/models/${id}/check`),
  selectableModels: () => get<SelectableModel[]>('/api/ai/models'),
  // measurement: Insights by meeting type, and shadow runs compared with the real outcome
  typeInsights: () => get<TypeInsights>('/api/insights/types'),
  shadow: (id: string) => get<ShadowView>(`/api/extensyvs/${id}/shadow`),
  recordShadow: (id: string, decisionId: string, realOptionId: string | null) =>
    post<ShadowComparison>(`/api/extensyvs/${id}/shadow/${decisionId}`, { real_option_id: realOptionId }),
  // setup: describe a meeting, repeat it, save it as a template
  setupDraft: (b: { intent: string; thread?: string; tz?: string; calendar?: { provider: string; event_id: string } }) => post<SetupDraft>('/api/setup/draft', b),
  previewRecurrence: (rule: RecurrenceRule, count = 4) => post<RecurrencePreview>('/api/setup/recurrence/preview', { rule, count }),
  templates: () => get<TemplateRow[]>('/api/setup/templates'),
  useTemplate: (id: string) => get<SetupDraft>(`/api/setup/templates/${id}`),
  saveTemplate: (b: { name: string; draft: unknown; shared: boolean }) => post<TemplateRow>('/api/setup/templates', b),
  patchTemplate: (id: string, b: { name?: string; shared?: boolean }) => patch<TemplateRow>(`/api/setup/templates/${id}`, b),
  deleteTemplate: (id: string) => del<void>(`/api/setup/templates/${id}`),
  series: () => get<SeriesRow[]>('/api/setup/series'),
  createSeries: (b: { rule: RecurrenceRule; lead_hours: number; extensyv_id?: string; draft?: unknown }) => post<SeriesRow>('/api/setup/series', b),
  patchSeries: (id: string, b: { rule?: RecurrenceRule; lead_hours?: number }) => patch<SeriesRow>(`/api/setup/series/${id}`, b),
  pauseSeries: (id: string) => post<SeriesRow>(`/api/setup/series/${id}/pause`),
  resumeSeries: (id: string) => post<SeriesRow>(`/api/setup/series/${id}/resume`),
  skipSeries: (id: string) => post<SeriesRow>(`/api/setup/series/${id}/skip`),
  deleteSeries: (id: string) => del<void>(`/api/setup/series/${id}`),  // prep: guided preparation before a mandate
  prep: (id: string) => get<PrepSession>(`/api/extensyvs/${id}/prep`),
  startPrep: (id: string, mode: PrepMode) => post<PrepSession>(`/api/extensyvs/${id}/prep`, { mode }),
  speechStatus: () => get<{ configured: boolean; provider: string | null; max_bytes: number }>('/api/speech/status'),
  voiceNotice: (id: string) => post<PrepSession>(`/api/extensyvs/${id}/prep/voice/notice`),
  voiceAsk: (id: string) => post<{ text: string; audio: string | null; mime: string | null; speech_error: string | null }>(`/api/extensyvs/${id}/prep/voice/ask`),
  voiceTurn: (id: string, clip: Blob) => {
    const form = new FormData()
    form.append('audio', clip, 'answer.webm')
    return postForm<VoiceTurn>(`/api/extensyvs/${id}/prep/voice`, form)
  },
  patchPrep: (id: string, b: { mode?: PrepMode; exclude?: string[]; mail?: boolean }) => patch<PrepSession>(`/api/extensyvs/${id}/prep`, b),
  answerPrep: (id: string, question_id: string, value: unknown) => post<PrepSession>(`/api/extensyvs/${id}/prep/answer`, { question_id, value }),
  chatPrep: (id: string, message: string, via: 'chat' | 'voice' = 'chat') => post<PrepChatResult>(`/api/extensyvs/${id}/prep/chat`, { message, via }),
  draftPrep: (id: string) => post<PrepSession>(`/api/extensyvs/${id}/prep/draft`),
  acceptPrep: (id: string, accept: Record<string, boolean>) => patch<PrepSession>(`/api/extensyvs/${id}/prep/draft`, { accept }),
  readbackPrep: (id: string) => post<PrepReadback>(`/api/extensyvs/${id}/prep/readback`),
  markPrep: (id: string, scenario_id: string, ok: boolean) =>
    post<{ ok: boolean; reopen_question_id: string | null; readback: PrepReadback | null }>(`/api/extensyvs/${id}/prep/marks`, { scenario_id, ok }),
  confirmPrep: (id: string) => post<unknown>(`/api/extensyvs/${id}/prep/confirm`),
  discardPrep: (id: string) => del<{ ok: boolean }>(`/api/extensyvs/${id}/prep`),
  // notifications: how a person is reached
  notifications: () => get<NotificationsOverview>('/api/notifications'),
  savePrefs: (b: Partial<Omit<NotificationPrefs, 'customized'>>) => put<NotificationPrefs>('/api/notifications/prefs', b),
  previewLadder: (b: { urgency: 'low' | 'normal' | 'high'; minutes_left?: number; per_kind?: LadderMap }) =>
    post<{ steps: LadderPreviewStep[] }>('/api/notifications/preview', { kind: 'decision_card', ...b }),
  vapid: () => get<{ configured: boolean; public_key: string | null }>('/api/notifications/vapid'),
  addChannel: (kind: NotificationChannelKind, address: string) => post<NotificationChannel>('/api/notifications/channels', { kind, address }),
  resendCode: (id: string) => post<NotificationChannel>(`/api/notifications/channels/${id}/code`),
  verifyChannel: (id: string, code: string) => post<NotificationChannel>(`/api/notifications/channels/${id}/verify`, { code }),
  patchChannel: (id: string, b: { notify?: boolean; reply?: boolean; authorize?: boolean }) =>
    patch<NotificationChannel>(`/api/notifications/channels/${id}`, b),
  removeChannel: (id: string) => del<NotificationChannel>(`/api/notifications/channels/${id}`),
  ackPing: (ref_type: string, ref_id: string) => post<{ acknowledged: number }>('/api/pings/ack', { ref_type, ref_id }),
  pings: () => get<Ping[]>('/api/pings'),
  // flows: the follow-through after an Extensyv
  extensyvFlows: (id: string) => get<Flow[]>(`/api/extensyvs/${id}/flows`),
  flowsWaiting: () => get<FlowsWaiting>('/api/flows/waiting'),
  flowInsights: () => get<FlowInsights>('/api/flows/insights'),
  acceptFlow: (id: string) => post<Flow>(`/api/flows/${id}/accept`),
  rejectFlow: (id: string) => post<Flow>(`/api/flows/${id}/reject`),
  cancelFlow: (id: string) => post<Flow>(`/api/flows/${id}/cancel`),
  editFlowStep: (flowId: string, stepId: string, b: { title?: string; owner_id?: string; due_days?: number }) =>
    patch<Flow>(`/api/flows/${flowId}/steps/${stepId}`, b),
  removeFlowStep: (flowId: string, stepId: string) => del<Flow>(`/api/flows/${flowId}/steps/${stepId}`),
  answerFlowStep: (stepId: string, answer: 'done' | 'approve' | 'reject' | 'yes' | 'no', note?: string) =>
    post<Flow>(`/api/flow-steps/${stepId}/answer`, { answer, note: note || undefined }),
  releaseFlowStep: (stepId: string, action: 'approve' | 'did_it' | 'reject', note?: string) =>
    post<Flow>(`/api/flow-steps/${stepId}/release`, { action, note: note || undefined }),
  retryFlowStep: (stepId: string) => post<Flow>(`/api/flow-steps/${stepId}/retry`),
  skipFlowStep: (stepId: string) => post<Flow>(`/api/flow-steps/${stepId}/skip`),
  // built-in follow-ups: polls, courses with grading, signature requests (all under their Extensyv)
  followups: (id: string) => get<ExtensyvFollowups>(`/api/extensyvs/${id}/followups`),
  myFollowups: () => get<MyFollowups>('/api/me/followups'),
  createPoll: (id: string, b: PollInput) => post<Poll>(`/api/extensyvs/${id}/polls`, b),
  pollVote: (id: string, pollId: string, options: string[]) => post<Poll>(`/api/extensyvs/${id}/polls/${pollId}/vote`, { options }),
  closePoll: (id: string, pollId: string) => post<Poll>(`/api/extensyvs/${id}/polls/${pollId}/close`),
  cancelPoll: (id: string, pollId: string) => post<Poll>(`/api/extensyvs/${id}/polls/${pollId}/cancel`),
  createCourse: (id: string, b: CourseInput) => post<Course>(`/api/extensyvs/${id}/courses`, b),
  editCourse: (id: string, courseId: string, b: Partial<CourseInput>) => patch<Course>(`/api/extensyvs/${id}/courses/${courseId}`, b),
  publishCourse: (id: string, courseId: string) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/publish`),
  closeCourse: (id: string, courseId: string) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/close`),
  cancelCourse: (id: string, courseId: string) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/cancel`),
  suggestQuestions: (id: string, courseId: string, count = 5) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/suggest-questions`, { count }),
  acceptQuestions: (id: string, courseId: string, ids: string[]) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/questions/accept`, { ids }),
  discardQuestions: (id: string, courseId: string, ids: string[] = []) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/questions/discard`, { ids }),
  setQuestions: (id: string, courseId: string, questions: QuestionInput[]) => patch<Course>(`/api/extensyvs/${id}/courses/${courseId}`, { questions }),
  moduleDone: (id: string, courseId: string, moduleId: string, done = true) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/modules/${moduleId}/done`, { done }),
  submitAttempt: (id: string, courseId: string, answers: Record<string, string[] | string>) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/attempts`, { answers }),
  suggestGrades: (id: string, courseId: string, attemptId: string) => post<Course>(`/api/extensyvs/${id}/courses/${courseId}/attempts/${attemptId}/suggest`),
  gradeAttempt: (id: string, courseId: string, attemptId: string, grades: { question_id: string; points: number; feedback?: string }[]) =>
    post<Course>(`/api/extensyvs/${id}/courses/${courseId}/attempts/${attemptId}/grade`, { grades }),
  certificate: (id: string, courseId: string) => get<Certificate>(`/api/extensyvs/${id}/courses/${courseId}/certificate`),
  requestSignatures: (id: string, b: SignatureInput) => post<SignatureRequest>(`/api/extensyvs/${id}/signatures`, b),
  sign: (id: string, requestId: string, b: { typed_name: string; body_hash: string; intent: boolean }) =>
    post<SignatureRequest>(`/api/extensyvs/${id}/signatures/${requestId}/sign`, b),
  declineSignature: (id: string, requestId: string, reason: string) => post<SignatureRequest>(`/api/extensyvs/${id}/signatures/${requestId}/decline`, { reason }),
  cancelSignatures: (id: string, requestId: string) => post<SignatureRequest>(`/api/extensyvs/${id}/signatures/${requestId}/cancel`),
  verifySignatures: (id: string, requestId: string) => get<SignatureCheck>(`/api/extensyvs/${id}/signatures/${requestId}/verify`),
  // reserved actions ("never without me")
  reserved: () => get<ReservedView>('/api/reserved'),
  addReservedClass: (class_id: string) => post<ReservedEntry>('/api/reserved/mine', { class_id }),
  addReservedRule: (rule: string) => post<ReservedEntry>('/api/reserved/mine', { rule }),
  removeReserved: (id: string) => del<ReservedEntry>(`/api/reserved/mine/${encodeURIComponent(id)}`),
  relaxReservedClass: (relax_class_id: string) => post<ReservedEntry>('/api/reserved/org', { relax_class_id }),
  addOrgReservedRule: (rule: string) => post<ReservedEntry>('/api/reserved/org', { rule }),
  removeOrgReserved: (id: string) => del<ReservedEntry>(`/api/reserved/org/${encodeURIComponent(id)}`),
  importFiles: (b: { provider: 'google' | 'microsoft'; file_ids: string[]; extensyv_id: string; visibility?: string }) =>
    post<{ results: ImportResult[]; imported: number }>('/api/integrations/files/import', b),
}

/** Multipart upload with progress (fetch has no upload progress). Resolves with the created document. */
export function uploadDocument(
  path: string, file: File, fields: Record<string, string>, onProgress?: (fraction: number) => void,
): { promise: Promise<LibraryDocument>; abort: () => void } {
  const xhr = new XMLHttpRequest()
  const promise = new Promise<LibraryDocument>((resolve, reject) => {
    const body = new FormData()
    body.append('file', file)
    for (const [k, v] of Object.entries(fields)) body.append(k, v)
    xhr.open('POST', path)
    xhr.withCredentials = true
    if (csrfToken) xhr.setRequestHeader('X-CSRF-Token', csrfToken)
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(e.loaded / e.total) }
    xhr.onload = () => {
      let j: { detail?: unknown } = {}
      try { j = JSON.parse(xhr.responseText) } catch { /* not json */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(j as LibraryDocument)
      else reject(new ApiError(xhr.status, typeof j.detail === 'string' ? j.detail : xhr.statusText || i18n.t('documents.upload.failed')))
    }
    xhr.onerror = () => reject(new ApiError(0, i18n.t('documents.upload.unreachable')))
    xhr.onabort = () => reject(new ApiError(0, i18n.t('documents.upload.cancelled')))
    xhr.send(body)
  })
  return { promise, abort: () => xhr.abort() }
}
/** The server's per-file limit (backend Settings.knowledge_max_bytes). */
export const MAX_UPLOAD_BYTES = 15_000_000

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
/** Auditors read; guests only take part in the Extensyvs they were invited to. */
export const canCreateRole = (role?: OrgRole) => !!role && role !== 'auditor' && role !== 'guest'
export const isGuestRole = (role?: OrgRole) => role === 'guest'
