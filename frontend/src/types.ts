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
  | 'field_max' | 'field_min' | 'field_required' | 'rule'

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
  /** an external guest of this Meenoe (backend: every participant entry, GET /api/meenoes and /api/meenoes/{id}) */
  is_guest: boolean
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
  rule?: VoteRule
  tally?: Tally | null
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
  effort?: Effort | null
  effort_auto?: boolean
  format_config?: Record<string, unknown>
  outcome_status?: 'draft' | 'approved' | null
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
  rule?: VoteRule
  threshold?: number | null
  approver_ids?: string[]
  veto_ids?: string[]
  quorum?: number | null
  voters?: string[]
  notice_hours?: number
  voting_deadline?: string | null
  proposal_option_id?: string | null
  outcome_reason?: string | null
  tally?: Tally | null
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
  // voting rules (governance): every eligible voter gets the card
  vote?: boolean
  rule?: VoteRule
  threshold?: number | null
  approver_ids?: string[]
  veto_ids?: string[]
  quorum?: number | null
  eligible?: string[]
  proposal_option_id?: string | null
  opens_at?: string
  closes_at?: string
  agent_recommendation?: AgentRecommendation | null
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
  rule?: VoteRule
  tally?: Tally | null
  my_vote?: Vote | null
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
  format?: FormatName
  effort?: Effort | null
  format_config?: Record<string, unknown>
}

export interface DecisionInput {
  title: string
  description: string
  decision_type: string
  options: Partial<Option>[]
  decider_id?: string | null
  deadline?: string | null
  rule?: VoteRule
  threshold?: number | null
  approver_ids?: string[]
  veto_ids?: string[]
  quorum?: number | null
  voters?: string[]
  notice_hours?: number
  voting_deadline?: string | null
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
  source?: string
  external_system?: string | null
  external_url?: string | null
  sync_status?: string | null
}
export interface PendingRating {
  decision_id: string
  decision_title: string
  meenoe_id?: string
  meenoe_title: string
  question: string
  requested_at?: string
  score?: number | null
  rated_at?: string | null
  chosen_option_label?: string | null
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
  follow_up_average?: number | null
  history?: TrustHistoryRow[]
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
  guest?: boolean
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
  /** why the check failed: an edit or mid-chain delete, or the newest entries were removed */
  reason?: 'edited' | 'truncated' | 'unanchored' | 'missing' | 'head_mismatch' | 'anchor_invalid' | 'meenoe_removed' | 'unregistered' | null
  /** audit log only: Meenoes it registered that no longer exist, and Meenoes it never registered */
  missing_meenoes?: string[]
  unregistered_meenoes?: string[]
  /** length and head hash, so they can be pinned outside the database */
  length?: number
  head?: string | null
  /** false for chains written before heads were recorded */
  anchored?: boolean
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
// ---- meeting formats (backend/app/services/formats, api/formats_api.py)
export type FormatName =
  | 'decision' | 'governance' | 'incident' | 'brainstorm' | 'status' | 'prioritization' | 'alignment' | 'retro' | 'conversation_prep'
export type Effort = 'fast' | 'standard' | 'thorough'
export interface FormatSpec {
  name: FormatName
  label: string
  protocol: 'decision' | 'format'
  rounds: string[]
  stations: string[]
  synthesis: string | null
  artifact: string | null
  config_keys: string[]
  human_inputs: string[]
  notes: string
}
export type FormatState = 'waiting' | 'running' | 'outcome_ready' | 'approved' | 'failed' | 'n/a'
export interface FormatEntry {
  id: string
  meenoe_id: string
  user_id: string
  name: string
  actor_kind: 'agent' | 'human' | 'system'
  round: number
  kind: string
  content: string
  payload: Record<string, any>
  visibility: string
  created_at: string
}
export type OutcomeKind = 'shortlist' | 'digest' | 'ranking' | 'alignment' | 'retro' | 'agenda'
export interface Outcome {
  id: string
  meenoe_id: string
  kind: OutcomeKind
  payload: Record<string, any>
  status: 'draft' | 'approved'
  approver_id: string | null
  approved_by: string | null
  approved_at: string | null
  created_at: string
  updated_at: string
}
export interface OutcomeView extends Outcome {
  format: FormatName
  state: FormatState
  action_items: ActionItem[]
}
export interface FormatView {
  meenoe_id: string
  format: FormatName
  effort: Effort | null
  effort_auto: boolean
  format_config: Record<string, any>
  spec: FormatSpec
  state: FormatState
  entries: FormatEntry[]
  outcome: Outcome | null
}
export interface ShortlistOption { id: string; label: string; detail: string; idea_ids: string[]; supporters: string[]; risks: string[] }
export interface Promotion { decision_id: string; meenoe_id: string; target: 'same' | 'new'; source: string; option_ids?: string[]; item_id?: string; at: string }
export interface PromoteInput {
  target?: 'same' | 'new'; option_ids?: string[]; item_id?: string; title?: string; description?: string; decider_id?: string
  decision_type?: string
}
export interface ActionItemInput { title: string; detail?: string; owner_id?: string | null; due_date?: string | null; decision_id?: string | null }
export interface ActionItemPatch {
  title?: string; detail?: string | null; owner_id?: string | null; due_date?: string | null; status?: ActionItem['status']; proposed?: false
}

// ---- governance (backend/app/services/governance.py)
export type VoteRule = 'single' | 'majority' | 'supermajority' | 'unanimous' | 'approvers' | 'consent'
export type VoteChoice = 'approve' | 'reject' | 'abstain'
export interface Tally {
  rule: VoteRule
  eligible: number
  cast: number
  approve_by_option: Record<string, number>
  reject: number
  abstain: number
  quorum_required: number
  quorum_met: boolean
  voting_open: boolean
  opens_at: string
  closes_at: string
  status: 'waiting_notice' | 'open' | 'passed' | 'failed'
  option_id: string | null
  reason: string | null
  blockers?: string[]
}
export interface Vote {
  user_id: string
  name: string
  choice: VoteChoice
  option_id: string | null
  option_label: string | null
  note: string | null
  iteration: number
  created_at: string
  updated_at: string | null
}
export interface VotesView { rule: VoteRule; tally: Tally | null; votes: Vote[] }
export interface AgentRecommendation {
  choice: VoteChoice
  option_id: string | null
  label: string | null
  confidence: number
  position: string
  reason: string | null
  source: string
}

// ---- knowledge (backend/app/api/knowledge_api.py)
export interface DocumentPreview extends LibraryDocument { preview: string; source_ref?: string | null }
export interface SearchHit { document_id: string; filename: string; chunk: number; score: number; excerpt: string }
export interface MeenoeCheckins { mine: CheckIn[]; counts: Record<string, number> | null }
export interface MandateAmend { notes_append?: string; red_lines_add?: string[]; priorities?: string[] }

// ---- guests (backend/app/services/guests.py grant_out)
export interface Guest {
  user_id: string
  name: string
  email: string | null
  meenoe_id: string
  authority_level: 'consulted' | 'informed'
  invited_by: string
  created_at: string
  expires_at: string
  revoked_at: string | null
  last_login_at: string | null
  status: 'active' | 'revoked' | 'expired'
}
export interface GuestInvite { email: string; name?: string; authority_level: 'consulted' | 'informed'; expires_in_days?: number }

// ---- trust (backend/app/services/trust.py)
export interface TrustHistoryRow {
  decision_id: string
  meenoe_id: string
  user_id: string
  score: number | null
  rated_at: string | null
  requested_at: string
  follow_up_score: number | null
  follow_up_at: string | null
  note?: string | null
  decision_title: string
  meenoe_title: string
  outcome: string | null
  chosen_option_id: string | null
  agent_top_choice: string | null
  my_choice: string | null
  agent_matched_me: boolean | null
}
export interface TrustSuggestion {
  kind: 'add_rule' | 'add_priority' | 'add_red_line' | 'edit_notes' | string
  text: string
  reason: string
  decision_ids: string[]
}
export interface TrustSuggestions { suggestions: TrustSuggestion[]; source: string; based_on: { ratings: number; low_ratings: number; mismatches: number } }

// ---- integrations (backend/app/api/integrations_api.py, integrations/connections.py)
export type ProviderId = 'jira' | 'linear' | 'asana' | 'google' | 'microsoft' | 'slack' | 'teams'
export interface ProviderConnection {
  provider: ProviderId
  label: string
  kinds: ('tracker' | 'calendar' | 'files' | 'chat')[]
  configured: boolean
  connected: boolean
  status: string | null
  account_label: string | null
  scopes: string[]
  last_error: string | null
  connected_at: string | null
  connected_by: string | null
}
export interface IntegrationSettings {
  tracker_provider: 'jira' | 'linear' | 'asana' | null
  tracker_target: Record<string, string> | null
  calendar_provider: 'google' | 'microsoft' | null
  files_providers: ('google' | 'microsoft')[] | null
  timezone: string | null
  webhook_secret_set: boolean
  tracker_webhook_url: string | null
  updated_at?: string | null
  updated_by?: string | null
}
export interface IntegrationSettingsInput {
  tracker_provider?: 'jira' | 'linear' | 'asana' | null
  tracker_target?: Record<string, string> | null
  calendar_provider?: 'google' | 'microsoft' | null
  files_providers?: ('google' | 'microsoft')[]
  timezone?: string | null
  webhook_secret?: string
}
export interface IntegrationsView {
  providers: ProviderConnection[]
  settings: IntegrationSettings
  endpoints: { oauth_redirect_uri: string; slack_interactivity_url: string; teams_messaging_endpoint: string; tracker_webhook_url: string }
}
export interface IntegrationJob {
  id: string
  kind: string
  provider: string
  target_id: string | null
  status: 'queued' | 'running' | 'done' | 'failed' | 'skipped'
  attempts: number
  last_error: string | null
  result: Record<string, unknown> | null
  created_at: string
  updated_at: string | null
  run_after: string | null
}
export interface CalendarEvent {
  provider: 'google' | 'microsoft'
  event_id: string
  title: string
  start: string
  end: string | null
  attendee_count: number
  recurring: boolean
  has_agenda: boolean
  web_link: string | null
  score: number
  could_be_meenoe: boolean
  reasons: string[]
  reason: string
  minutes: number
  suggested_format: FormatName
}
export interface CalendarDraft {
  title: string
  objective: string
  agenda: string[]
  start_time: string
  duration_minutes: number
  invitees: { user_id: string; name: string; email: string | null; authority_level: Authority }[]
  unmatched_attendees: string[]
  format: FormatName
  suggested_format: FormatName
  format_reason: string
  source: { provider: string; event_id: string; web_link: string | null }
}
export interface DriveFile {
  provider: 'google' | 'microsoft'
  file_id: string
  name: string | null
  mime: string | null
  size: number | null
  modified_at: string | null
  web_url: string | null
  owner: string | null
  folder: boolean
}
export interface ImportResult { file_id: string; status: 'imported' | 'failed' | 'skipped'; name?: string; error?: string; document_id?: string }