export type MeenoeStatus = 'setup' | 'locked' | 'running' | 'closed'
export type DecisionStatus = 'open' | 'converging' | 'escalated' | 'decided' | 'failed'
export type DecisionPhase = 'idle' | 'running' | 'awaiting_human' | 'takeover'
export type Authority = 'decider' | 'consulted' | 'informed'

export interface User {
  id: string
  name: string
  title: string
  roles: string[]
}

export type ConstraintKind = 'max_amount' | 'max_term_months' | 'approval_above' | 'required_signoff'

export interface Constraint {
  id?: string
  kind: ConstraintKind
  label: string
  params: Record<string, unknown>
}

export interface Participant {
  id: string
  user_id: string
  name: string
  title: string
  roles: string[]
  authority_level: Authority
  configured: boolean
  locked: boolean
  locked_at: string | null
  agent_state: 'active' | 'frozen'
  // only present for the viewer's own mandate
  preferences?: MandatePreferences
  rules?: string[]
  escalation_thresholds?: { stakes_above?: number }
}

export interface MandatePreferences {
  priorities?: string[]
  red_lines?: string[]
  notes?: string
  [k: string]: unknown
}

export interface MandateInput {
  preferences: MandatePreferences
  rules: string[]
  escalation_thresholds: { stakes_above?: number }
}

export interface DecisionSummary {
  id: string
  title: string
  status: DecisionStatus
  phase: DecisionPhase
  decider_id: string
}

export interface Meenoe {
  id: string
  title: string
  objective: string
  agenda: string[]
  constraints: Constraint[]
  owner_id: string
  start_time: string
  duration_minutes: number
  status: MeenoeStatus
  /** decision | governance | incident | …; older servers leave it out ("decision") */
  format?: string
  updated_at?: string
  channel_id: string | null
  created_at: string
  participants: Participant[]
  decision_summaries: DecisionSummary[]
}

export interface Option {
  id: string
  label: string
  detail?: string
  amount?: number
  term_months?: number
  reversible?: boolean
  exit_clause?: boolean
  amended?: boolean
  parent_id?: string
}

export interface Decision {
  id: string
  meenoe_id: string
  title: string
  description: string
  decision_type: string
  options: Option[]
  decider_id: string
  deadline: string
  status: DecisionStatus
  phase: DecisionPhase
  iteration: number
  takeover_by: string | null
  chosen_option_id: string | null
  created_at: string
  signoffs: string[]
  commitment?: { id: string; option_id: string; summary: string; committed_by: string; created_at: string } | null
  cards?: CardView[]
}

export type MessageKind =
  | 'position' | 'proposal' | 'evidence' | 'objection' | 'revision' | 'directive' | 'convergence' | 'system'

export interface Message {
  id: string
  seq: number
  meenoe_id: string
  decision_id: string
  actor_id: string
  actor_kind: 'agent' | 'human' | 'system'
  actor_name: string
  iteration: number
  round: number
  kind: MessageKind
  content: string
  metadata: Record<string, unknown>
  created_at: string
}

// ---- full agent (harness) runs: how an agent message was produced, and the steps streamed while it works
/** `actor` is "agent" or "subagent:<label>"; `t` is seconds since the agent started. */
interface StepBase { actor: string; t: number }
export type AgentStep = StepBase & (
  | { kind: 'tool_call'; tool: string; input: string; id: string }
  | { kind: 'tool_result'; tool: string; output: string; error: boolean; id: string }
  | { kind: 'subagent'; label: string }
  | { kind: 'message'; text: string }
  | { kind: 'thinking'; text: string }
  | { kind: 'retry'; attempt: number; of: number; reason: string }
  | { kind: 'error'; code: string; message: string }
)
export interface HarnessRun {
  engine: 'harness'
  seconds: number
  model_requests: number
  tool_calls: number
  web_searches: number
  web_fetches: number
  subagents: string[]
  sources: string[]
  steps: AgentStep[]
}
/** The full agent failed and the classic single model call answered instead. */
export interface LlmFallbackRun {
  engine: 'llm'
  fallback_reason: string
}
export type AgentRun = HarnessRun | LlmFallbackRun
export type AgentStation = 'proposal' | 'evidence' | 'objection'

export interface CardAction {
  id: 'approve' | 'object' | 'takeover'
  label: string
  option_id?: string
}

export interface CardPayload {
  decision_id: string
  title: string
  card_type: 'recommendation' | 'disagreement'
  summary: string
  recommendation: string
  recommended_option_id: string | null
  confidence: number
  strongest_objection: string
  objection_severity?: number
  stakes: 'low' | 'medium' | 'high'
  reversible: boolean
  deadline: string
  options: CardAction[]
  options_shown: Option[]
  factions: { option_id: string; label: string; agents: string[]; summary: string }[]
  escalations: { user_id: string; name: string; threshold: number; note: string }[]
  convergence: { score: number; reason: string; converged: boolean }
  iteration: number
}

export interface CardView {
  id: string
  decision_id: string
  meenoe_id: string
  meenoe_title: string
  decision_title: string
  user_id: string
  card_type: 'recommendation' | 'disagreement'
  status: 'pending' | 'answered' | 'superseded'
  iteration: number
  shown_at: string
  viewed_at: string | null
  response: 'approve' | 'object' | 'takeover' | null
  response_option_id: string | null
  response_at: string | null
  user_note: string | null
  payload: CardPayload
  blockers: Record<string, string[]>
  decision_status: DecisionStatus
}

export interface LedgerEvent {
  id: string
  seq: number
  meenoe_id: string
  decision_id: string | null
  event_type: string
  actor_id: string
  actor_name: string
  payload: Record<string, any>
  created_at: string
  hash: string
  prev_hash: string
}

export interface SystemInfo {
  llm: { provider: string; model?: string; base_url?: string }
  bus: { bus: string; connected: boolean; detail: string }
  agents?: { engine: 'harness' | 'stations'; configured: string; detail?: string }
  step_delay_seconds: number
  version: string
}

export interface Violation {
  constraint_id: string
  kind: string
  label: string
  reason: string
}

export interface MeenoeCreateInput {
  title: string
  objective: string
  agenda: string[]
  constraints: Constraint[]
  start_time: string
  duration_minutes: number
  invitees: { user_id: string; authority_level: Authority }[]
  decisions: DecisionInput[]
}

export interface DecisionInput {
  title: string
  description: string
  decision_type: string
  options: Partial<Option>[]
  decider_id?: string | null
  deadline?: string | null
}

// ---- identity, organizations, administration
export type OrgRole = 'owner' | 'admin' | 'member' | 'auditor' | 'guest'

// ---- work that waits for a person: agent check-ins, action items, representation ratings
export interface CheckIn {
  id: string
  meenoe_id: string
  decision_id: string
  decision_title?: string | null
  question: string
  options: string[] | null
  default_answer: string | null
  status: 'pending' | 'answered' | 'expired' | 'defaulted'
  answer?: string | null
  asked_at: string
  wait_until?: string | null
  answered_at?: string | null
  expires_at: string | null
}
export interface ActionItem {
  id: string
  meenoe_id: string
  meenoe_title?: string | null
  decision_id?: string | null
  title: string
  detail?: string | null
  owner_id: string | null
  owner_name?: string | null
  due_date: string | null
  status: 'open' | 'in_progress' | 'done' | 'cancelled'
  proposed: boolean
  created_at?: string
}
export interface PendingRating {
  decision_id: string
  decision_title: string
  meenoe_id?: string
  meenoe_title: string
  question: string
  requested_at?: string
}
export interface TrustPending {
  ratings: PendingRating[]
  follow_ups?: PendingRating[]
}
export interface TrustMe {
  average_score: number | null
  ratings_count: number
  pending_count?: number
  alignment_rate: number | null
  alignment_samples?: number
  /** only on servers that also report time returned per person */
  hours_returned?: number
  trend?: TrustTrendPoint[]
}
export interface TrustTrendPoint {
  month: string
  decisions?: number
  average_score?: number | null
  decider_alignment_rate?: number | null
  hours_returned?: number
}
export interface TrustOrg {
  decisions: number
  decided: number
  ratings_count: number
  average_score: number | null
  decider_alignment_rate: number | null
  average_minutes_to_decision: number | null
  average_iterations: number | null
  human_interventions: number
  minutes_returned: number
  hours_returned: number
  users: { user_id: string; name: string; ratings_count: number; average_score: number | null; agent_alignment_rate: number | null }[]
  trend: TrustTrendPoint[]
}
export interface LibraryDocument {
  id: string
  meenoe_id: string | null
  owner_id: string
  owner_name: string | null
  filename: string
  mime: string
  kind: string
  size: number
  sha256: string
  source: string
  visibility: string
  status: string
  chunks: number
  created_at: string
}
export interface DirectoryUser extends User {
  email: string | null
}
export interface Me {
  user: { id: string; name: string; title: string; email: string | null; status: string }
  org: { id: string; name: string; slug: string }
  membership: { role: OrgRole; functional_roles: string[] }
  orgs: { id: string; name: string; slug: string; role: OrgRole }[]
  csrf_token: string
  session: { method: string; expires_at: string; idle_minutes: number }
}
export interface AuthConfig {
  sso: boolean
  dev_login: boolean
}
export interface DevUser {
  email: string
  name: string
  title: string
  orgs: string[]
}
export interface SessionInfo {
  id: string
  current: boolean
  method: string
  ip: string | null
  user_agent: string | null
  created_at: string
  last_seen_at: string | null
}
export interface OrgSettings {
  retention_days?: number | null
  llm_monthly_call_budget?: number | null
  jit_provisioning?: boolean
  jit_default_role?: 'member' | 'auditor'
}
export interface Org {
  id: string
  name: string
  slug: string
  status: string
  created_at: string
  settings?: OrgSettings
  external_id?: string | null
}
export interface Member {
  user_id: string
  name: string
  title: string
  email: string | null
  user_status: string
  role: OrgRole
  functional_roles: string[]
  status: 'invited' | 'active' | 'deactivated'
  source: string
  created_at: string
  last_login_at: string | null
}
export interface ScimToken {
  id: string
  name: string
  created_by: string
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
}
export interface NewScimToken extends ScimToken {
  token: string
  scim_base_url: string
}
export interface AuditEvent {
  id: string
  seq: number
  event_type: string
  actor_id: string
  actor_name: string
  target_id: string | null
  target_name: string | null
  payload: Record<string, unknown>
  ip: string | null
  created_at: string
  hash: string
}
export interface ChainCheck {
  ok: boolean
  events: number
  broken_at: string | null
}
export interface Usage {
  budget: number | null
  months: { month: string; calls: number; prompt_tokens: number; completion_tokens: number; by_station: Record<string, number> }[]
}
export type LlmProvider = 'openai' | 'ollama'
export type LlmConfig =
  | { configured: false; source: 'platform'; provider: string }
  | {
    configured: true
    source: 'organization'
    provider: LlmProvider
    base_url: string
    model: string
    has_api_key: boolean
    updated_by: string
    updated_at: string
  }
/** `api_key`: omit to keep the stored key, "" to remove it, a value to replace it. */
export interface LlmConfigInput {
  provider: LlmProvider
  base_url: string
  model: string
  api_key?: string
}
export type WebhookKind = 'slack' | 'teams' | 'generic'
export interface Webhook {
  id: string
  kind: WebhookKind
  name: string
  url_hint: string
  events: string[]
  active: boolean
  created_by: string
  created_at: string
  last_status: string | null
  last_delivery_at: string | null
}
/** Only generic webhooks come back with a signing secret, once. */
export interface NewWebhook extends Webhook {
  signing_secret?: string
}
export interface WebhookList {
  events: string[]
  webhooks: Webhook[]
}
export interface WebhookInput {
  kind: WebhookKind
  name: string
  url: string
  events: string[]
}
export interface WebhookDelivery {
  id: string
  event: string
  status: 'queued' | 'sending' | 'sent' | 'failed'
  attempts: number
  last_error: string | null
  created_at: string
  sent_at: string | null
}