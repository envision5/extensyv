export type ExtensyvStatus = 'setup' | 'locked' | 'running' | 'closed'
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
  /** an external guest of this Extensyv (backend: every participant entry, GET /api/extensyvs and /api/extensyvs/{id}) */
  is_guest: boolean
  // only present for the viewer's own mandate
  preferences?: MandatePreferences
  rules?: string[]
  escalation_thresholds?: { stakes_above?: number }
  agent_model_id?: string | null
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
  /** the model for this person's agent, from what the organization offers; leave it out to keep the choice, null for the default */
  agent_model_id?: string | null
}

/** A person's last configured mandate, offered on a new Extensyv as a starting point. Read-only until they save. */
export interface PreviousMandate {
  available: boolean
  extensyv_id?: string
  extensyv_title?: string
  authority_level?: Authority
  /** false when it was written for another role (e.g. as decider, and this time they are consulted) */
  same_authority_level?: boolean
  locked_at?: string
  preferences?: MandatePreferences
  rules?: string[]
  escalation_thresholds?: { stakes_above?: number }
  agent_model_id?: string | null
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

export interface Extensyv {
  id: string
  title: string
  objective: string
  agenda: string[]
  constraints: Constraint[]
  owner_id: string
  start_time: string
  duration_minutes: number
  status: ExtensyvStatus
  /** decision | governance | incident | …; older servers leave it out ("decision") */
  format?: string
  updated_at?: string
  effort?: Effort | null
  effort_auto?: boolean
  format_config?: Record<string, unknown>
  outcome_status?: 'draft' | 'approved' | null
  /** runs next to a real meeting or a past decision; compared with what really happened, never acted on */
  shadow?: boolean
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
  extensyv_id: string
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
  extensyv_id: string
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
  // why there is no recommendation: a real split, a red line against the option everyone prefers, or a
  // disagreement about the order behind an agreed first choice
  no_consensus?: 'split' | 'red_line' | 'ranking' | null
  escalations: { user_id: string; name: string; threshold: number; note: string }[]
  convergence: { score: number; reason: string; converged: boolean }
  // what each agent's position rested on: states only, never a mandate's content. Absent on cards made before it was recorded.
  basis?: {
    people: { user_id: string; name: string; state: 'written' | 'empty' | 'default' }[]
    written: number
    total: number
    all_written: boolean
  }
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
  extensyv_id: string
  extensyv_title: string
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

/** What the clerk read to answer one question (the trace under the answer). */
export interface ClerkRead {
  tool: string
  args: Record<string, unknown>
  summary: string
  error: boolean
}

/** One turn of the private conversation about a card. */
export interface ClerkMessage {
  role: 'you' | 'clerk'
  text: string
  at: string
  citations?: string[]
  read?: ClerkRead[]
  engine?: string
}

export interface CardAsk {
  card_id: string
  messages: ClerkMessage[]
  turn_count: number
  max_turns: number
  engine?: string
  seconds?: number
}

export interface LedgerEvent {
  id: string
  seq: number
  extensyv_id: string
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

export interface ExtensyvCreateInput {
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
  shadow?: boolean
  /** the model for the owner's own agent, from what the organization offers */
  agent_model_id?: string | null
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
  extensyv_id: string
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
  extensyv_id: string
  extensyv_title?: string | null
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
  extensyv_id?: string
  extensyv_title: string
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
  extensyv_id: string | null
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
  /** numbers an organization can tune (null puts the platform's value back); see AppSettingRow */
  insights_min_evidence?: number | null
  insights_min_pings?: number | null
  trust_minutes_per_action?: number | null
  ping_escalation_minutes_max?: number | null
  setup_default_duration_minutes?: number | null
  setup_default_lead_hours?: number | null
}
export interface Org {
  id: string
  name: string
  slug: string
  status: string
  created_at: string
  settings?: OrgSettings
  external_id?: string | null
  /** what forms start from; every member gets these */
  defaults?: { setup_default_duration_minutes: number; setup_default_lead_hours: number }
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
  reason?: 'edited' | 'truncated' | 'unanchored' | 'missing' | 'head_mismatch' | 'anchor_invalid' | 'extensyv_removed' | 'unregistered' | null
  /** audit log only: Extensyvs it registered that no longer exist, and Extensyvs it never registered */
  missing_extensyvs?: string[]
  unregistered_extensyvs?: string[]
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
  | 'decision' | 'governance' | 'incident' | 'brainstorm' | 'status' | 'prioritization' | 'alignment' | 'retro' | 'conversation_prep' | 'learning'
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
  extensyv_id: string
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
export type OutcomeKind = 'shortlist' | 'digest' | 'ranking' | 'alignment' | 'retro' | 'agenda' | 'learning'
export interface Outcome {
  id: string
  extensyv_id: string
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
  extensyv_id: string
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
export interface Promotion { decision_id: string; extensyv_id: string; target: 'same' | 'new'; source: string; option_ids?: string[]; item_id?: string; at: string }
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
export interface ExtensyvCheckins { mine: CheckIn[]; counts: Record<string, number> | null }
export interface MandateAmend { notes_append?: string; red_lines_add?: string[]; priorities?: string[] }

// ---- guests (backend/app/services/guests.py grant_out)
export interface Guest {
  user_id: string
  name: string
  email: string | null
  extensyv_id: string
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
  extensyv_id: string
  user_id: string
  score: number | null
  rated_at: string | null
  requested_at: string
  follow_up_score: number | null
  follow_up_at: string | null
  note?: string | null
  decision_title: string
  extensyv_title: string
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
  could_be_extensyv: boolean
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

/** "Never without me": what software never does without a person (backend app/reserved). */
export type ReservedState = 'floor' | 'org' | 'personal' | 'relaxed'
export interface ReservedClass {
  id: string
  label: string
  description: string
  modes: string[]
  state: ReservedState
  on: boolean
  floor: boolean
  removable_by_me: boolean
  personal_entry_id: string | null
  org_relaxed: boolean
  org_relax_entry_id: string | null
}
export interface ReservedRule { id: string; text: string }
export interface ReservedView { classes: ReservedClass[]; my_rules: ReservedRule[]; org_rules: ReservedRule[] }
export interface ReservedEntry {
  id: string
  tier: 'org' | 'personal'
  effect: 'require' | 'relax'
  class_id: string | null
  rule: string | null
  created_at: string
  removed_at: string | null
}

/** Flows: the follow-through after an Extensyv (backend app/flows). */
export type FlowStatus = 'proposing' | 'proposed' | 'active' | 'blocked' | 'done' | 'cancelled' | 'rejected'
export type FlowStepStatus = 'pending' | 'ready' | 'running' | 'waiting' | 'awaiting_human' | 'held' | 'done' | 'failed' | 'skipped' | 'cancelled'
export type FlowStepKind = 'action_item' | 'tracker_ticket' | 'approval' | 'check' | 'draft_document' | 'notify' | 'calendar_event' | 'publish_minutes' | 'wait' | 'webhook' | 'spawn_extensyv' | 'poll' | 'course' | 'signature'
export interface FlowHold { classes: string[]; modes: ('human_does' | 'human_authorizes')[]; approvers: string[]; approved: boolean; human: boolean }
/** The poll, course or signature request a built-in step opened. pending is how many people still have something to do. */
export interface FlowStepRef { type: 'poll' | 'course' | 'signature'; id: string; status: string; pending: number }
export interface FlowStep {
  ref?: FlowStepRef | null
  id: string; flow_id: string; key: string; kind: FlowStepKind; title: string; owner_id: string | null; owner_name: string | null
  depends_on: string[]; status: FlowStepStatus; locked: boolean; due_at: string | null; attempts: number; last_error: string | null
  output: Record<string, unknown>; params: Record<string, unknown>; hold: FlowHold | null; overdue: boolean; can_act: boolean
  started_at: string | null; finished_at: string | null
}
export interface Flow {
  id: string; extensyv_id: string; extensyv_title: string; decision_id: string | null; template: string; title: string; status: FlowStatus
  anchor: { event: string; hash: string }; proposer: { status: 'ok' | 'abstained'; note?: string; reason?: string } | null
  accepted_by: string | null; accepted_by_name: string | null; created_at: string; completed_at: string | null; can_steer: boolean
  steps: FlowStep[]
}
export interface WaitingStep extends FlowStep { flow_title: string; extensyv_id: string; extensyv_title: string }
export interface FlowsWaiting { waiting_on_me: WaitingStep[]; i_am_waiting_on: WaitingStep[] }
export interface FlowInsights {
  flows: { total: number; by_status: Record<string, number> }
  templates: { key: string; name: string; flows: number; started: number; done: number; completion_rate: number | null; median_hours_to_done: number | null }[]
  steps: { total: number; late: number; most_late: { kind: string; key: string; late: number }[] }
}

/** Pings and channels: how a person is reached (backend app/pings). */
export type NotificationChannelKind = 'in_app' | 'email' | 'slack' | 'teams' | 'push' | 'whatsapp' | 'sms' | 'voice'
/** One request for a person's attention. `outcome_ready` is a notice, not a request: it says what a closed space produced. */
export interface Ping {
  id: string; kind: string; title: string; path: string; urgency: 'low' | 'normal' | 'high'
  status: string; respond_by: string | null; created_at: string; ref_type: string; ref_id: string
  extensyv_id: string | null; rung: number; digest: boolean
  acknowledged_at: string | null; escalated_at: string | null
}
export interface LadderRung { channels: NotificationChannelKind[]; wait: number }
export type LadderMap = Record<string, Partial<Record<'low' | 'normal' | 'high', LadderRung[]>>>
export interface NotificationPrefs {
  timezone: string; quiet_hours: { start: string; end: string } | null; per_kind: LadderMap; digest_at: string
  paused_until: string | null; muted_extensyvs: Record<string, string>; reply_max_stakes: 'low' | 'medium' | 'high'; customized: boolean
}
export interface NotificationChannel {
  id: string; kind: NotificationChannelKind; label: string; hint: string; status: 'pending' | 'active' | 'revoked'; verified: boolean
  privileges: { notify: boolean; reply: boolean; authorize: boolean }; priority: number; assurance: 'low' | 'medium' | 'high'
  can_reply: boolean; full_card: boolean; created_at: string
}
export interface AvailableChannel {
  kind: NotificationChannelKind; label: string; assurance: 'low' | 'medium' | 'high'; can_reply: boolean; full_card: boolean
  user_managed: boolean; configured: boolean; available: boolean
}
export interface NotificationsOverview {
  prefs: NotificationPrefs; channels: NotificationChannel[]; available: AvailableChannel[]
  defaults: Record<'low' | 'normal' | 'high', LadderRung[]>; stakes: ('low' | 'medium' | 'high')[]
}
export interface LadderPreviewStep { rung: number; at_minute: number; channels: NotificationChannelKind[]; owner_notice?: boolean }

/** Prep: guided preparation before a mandate (backend app/prep). Only the person themselves ever receives this. */
export type PrepMode = 'form' | 'chat' | 'voice'
export type PrepStatus = 'none' | 'started' | 'answering' | 'drafted' | 'confirmed'
export interface PrepQuestion {
  id: string; topic: string; text: string; type: 'notes' | 'rank' | 'number' | 'text' | 'choice' | 'yes_no'; options: string[]
  field: string; purpose: string; required: boolean; decision_id: string
}
export interface PrepSource { id: string; kind: string; title: string; included: boolean; always?: boolean }
export interface PrepDraftField {
  id: string; field: 'priorities' | 'red_line' | 'term_limit' | 'rule' | 'notes' | 'stakes_above'; value: unknown
  origin: 'stated' | 'inferred' | 'suggested'; source: string; question_id: string; accepted: boolean
}
export interface PrepScenario { id: string; kind: 'option' | 'edge'; prompt: string; agent_would: string; question_id: string; ok?: boolean | null }
export interface PrepReadback { summary: string; scenarios: PrepScenario[]; all_ok: boolean }
export interface PrepSession {
  id?: string; extensyv_id: string; status: PrepStatus; mode: PrepMode; modes_used: PrepMode[]; plan_source: 'standard' | 'assistant'
  plan_note: string; questions: PrepQuestion[]; answers: Record<string, unknown>; current: PrepQuestion | null
  sources: PrepSource[]; transcript: { role: 'person' | 'assistant'; text: string; at: string }[]
  draft: { fields: PrepDraftField[] } | null; readback: PrepReadback | null
  mail: { enabled: boolean; connected: 'google' | 'microsoft' | null; can_connect: ('google' | 'microsoft')[]; count: number }
  voice: { configured: boolean; notice_given: boolean }
}
export interface VoiceTurn {
  transcript: string; reply: string; answered: string | null; done: boolean; session: PrepSession
  audio: string | null; mime: string | null; speech_error: string | null
}
export interface PrepChatResult { reply: string; answered: string | null; done: boolean; session: PrepSession }
// ----------------------------------------------------------------------------------------------- setup assistant, series, templates
export interface RecurrenceRule {
  freq: 'daily' | 'weekly' | 'monthly'
  interval: number
  /** Monday is 0, Sunday is 6 */
  weekdays?: number[]
  day_of_month?: number
  time: string
  tz: string
}
export interface SuggestedConstraint {
  kind: ConstraintKind
  params: Record<string, unknown>
  label: string
  /** the owner's own words this came from */
  quote: string
  reason: string
  suggested: true
}
export interface SetupDraftDecision {
  title: string
  description: string
  decision_type: string
  options: { label: string; detail?: string; amount?: number; term_months?: number }[]
  decider_id?: string
}
export interface SetupDraft {
  title: string
  objective: string
  agenda: string[]
  format: FormatName
  format_config: Record<string, unknown>
  duration_minutes: number
  start_time: string | null
  decisions: SetupDraftDecision[]
  invitees: { user_id: string; name?: string; email?: string; authority_level: Authority }[]
  unmatched: string[]
  suggested_constraints: SuggestedConstraint[]
  live_recommended: boolean
  live_reason: string
  notes: string[]
  source: { drafted_by?: 'assistant' | 'offline'; template_id?: string }
  suggested_rule?: RecurrenceRule | null
}
export interface TemplateRow {
  id: string
  name: string
  shared: boolean
  owner_id: string
  mine: boolean
  title: string
  format: FormatName
  decisions: number
  invitees: number
  created_at: string | null
}
export interface SeriesRow {
  id: string
  title: string
  owner_id: string
  rule: RecurrenceRule
  describe: string
  next_start: string
  lead_hours: number
  active: boolean
  last_extensyv_id: string | null
  last_error: string | null
  format: FormatName
  invitees: number
  decisions: number
}
export interface RecurrencePreview {
  rule: RecurrenceRule
  describe: string
  next: string[]
}
// ----------------------------------------------------------------------------------------------- measurement
export interface ShadowComparison {
  decision_id: string
  title: string
  recorded: boolean
  real_option_id: string | null
  recorded_before_card: boolean | null
  card_kind: 'recommendation' | 'disagreement' | null
  recommended_option_id: string | null
  /** null: nothing to compare (no card yet, a split card, or no recorded outcome) */
  matched: boolean | null
}
export interface ShadowView {
  shadow: boolean
  comparisons: ShadowComparison[]
}
export interface TypeShadow {
  extensyvs: number
  compared: number
  needed: number
  measured: boolean
  scored?: number
  agreement_rate?: number | null
  before_card_share?: number | null
}
export interface TypeInsight {
  format: FormatName
  extensyvs: number
  /** closed decisions (or closed Extensyvs for formats that do not decide) */
  closed: number
  needed: number
  measured: boolean
  decided?: number
  agreement_rate?: number | null
  recommendation_share?: number | null
  mandates?: { decisions: number; recorded: number; all_written: number; share: number | null }
  live?: { extensyvs: number; by_agents: number; by_people: number }
  minutes_returned?: number
  flows?: { started: number; done: number; completion_rate: number | null }
  ping_response?: { channel: string; answered: number; median_minutes: number | null }[]
  shadow: TypeShadow
}
export interface TypeInsights {
  min_evidence: number
  types: TypeInsight[]
}
// ----------------------------------------------------------------------------------------------- models, voice and tunable numbers
export type StationGroup = 'agents' | 'formats' | 'assistants' | 'judges'
export interface AiStation {
  name: string
  group: StationGroup
  /** the organization's own model for this station, or "" */
  model: string
  /** the model it uses when none is set */
  default: string
}
export interface AiEndpointView {
  base_url: string
  model: string
  language?: string
  voice?: string
  base_url_custom: boolean
  model_custom: boolean
  language_custom?: boolean
  voice_custom?: boolean
  has_api_key: boolean
  platform_available: boolean
}
export interface AiSettings {
  default_model: string
  default_text_model_id?: string | null
  provider: string
  own_provider: boolean
  stations: AiStation[]
  groups: StationGroup[]
  temperature: number | null
  timeout_seconds: number | null
  platform: { temperature: number; timeout_seconds: number }
  speech: { enabled: boolean; platform_provider: string; stt_model_id?: string | null; tts_model_id?: string | null; stt: AiEndpointView; tts: AiEndpointView }
  updated_by: string | null
  updated_at: string | null
}
/** Present and empty clears; absent keeps. `api_key` absent keeps the stored key, "" removes it. */
export interface AiEndpointInput {
  base_url?: string
  model?: string
  language?: string
  voice?: string
  api_key?: string
}
export interface AiSettingsInput {
  station_models?: Record<string, string>
  default_text_model_id?: string | null
  stt_model_id?: string | null
  tts_model_id?: string | null
  temperature?: number | null
  timeout_seconds?: number | null
  speech_enabled?: boolean
  stt?: AiEndpointInput
  tts?: AiEndpointInput
}
export interface AiCheck {
  ok: boolean
  provider?: string
  model?: string
  ms?: number
  note?: string
  error?: string
  bytes?: number
  heard?: string
}
export interface AppSettingRow {
  key: keyof OrgSettings & string
  group: 'measurement' | 'notifications' | 'setup'
  kind: 'int' | 'float'
  min: number
  max: number
  default: number
  value: number
  custom: boolean
}
// ----------------------------------------------------------------------------------------------- providers and the model catalog
export type ModelKind = 'text' | 'stt' | 'tts'
export interface ProviderRow {
  /** "default" is the provider the organization already had: its own endpoint, or the platform's */
  id: string
  name: string
  kind: 'openai' | 'ollama'
  base_url: string
  has_api_key: boolean
  enabled: boolean
  editable: boolean
  own?: boolean
  models_checked_at: string | null
  discovered: number
}
export interface ProviderInput {
  name: string
  kind: 'openai' | 'ollama'
  base_url: string
  api_key?: string
}
export interface CatalogModel {
  id: string
  provider_id: string
  provider_name: string
  model_id: string
  kind: ModelKind
  label: string
  enabled: boolean
  user_selectable: boolean
  options: { language?: string; voice?: string }
  /** how many agents in open Extensyvs and organization settings use it */
  in_use: number
}
export interface DiscoveredModel {
  id: string
  /** what it is probably for; "other" is embeddings, images and the like */
  kind: ModelKind | 'other'
  /** the kinds already in the catalog */
  added: ModelKind[]
}
export interface ModelItemInput {
  model_id: string
  kind: ModelKind
  label?: string
  user_selectable?: boolean
  options?: { language?: string; voice?: string }
}
export interface SelectableModel {
  id: string
  label: string
  model_id: string
  provider_name: string
}
/** Built-in follow-ups: polls, courses with grading, signature requests (backend app/services/polls.py, courses.py, signatures.py). */
export type PollKind = 'single' | 'multi' | 'approval'
export type PollRule = 'plurality' | 'majority' | 'unanimous' | 'threshold'
export type PollStatus = 'open' | 'closed' | 'cancelled'
export interface PollOption { id: string; label: string }
export type PollOutcome = 'winner' | 'selected' | 'passed' | 'rejected' | 'tie' | 'no_votes' | 'no_quorum' | 'no_majority' | 'not_unanimous' | 'below_threshold'
export interface PollResult {
  rule: PollRule; kind: PollKind; counts: Record<string, number>; percent: Record<string, number>; base: number; turnout: number
  eligible: number; abstained: number; turnout_percent: number; quorum: number; quorum_met: boolean; winner: string | null
  selected: string[]; leaders: string[]; outcome: PollOutcome
}
export interface Poll {
  id: string; extensyv_id: string; flow_step_id: string | null; title: string; detail: string; kind: PollKind; options: PollOption[]
  max_choices: number; secret: boolean; allow_change: boolean; show_progress: boolean; auto_close: boolean; rule: PollRule
  threshold: number | null; quorum: number; status: PollStatus; closes_at: string | null; closed_at: string | null; closed_reason: string
  created_by: string; created_by_name: string | null; created_at: string; content_hash: string
  eligible: boolean; voters: number; voted: number; voted_ids: string[]; have_voted: boolean
  my_vote: { options: string[]; receipt: string; revision: number; cast_at: string; updated_at: string } | null
  result: PollResult | null; running?: PollResult; votes: { user_id: string; name: string; options: string[] }[] | null
  pending: { user_id: string; name: string }[] | null
}
export interface PollInput {
  title: string; detail?: string; kind: PollKind; options: string[]; max_choices?: number; secret?: boolean; allow_change?: boolean
  show_progress?: boolean; auto_close?: boolean; rule: PollRule; threshold?: number | null; quorum?: number; voters?: string[] | null
  closes_at?: string | null
}
export type QuestionType = 'single' | 'multi' | 'true_false' | 'short'
export interface CourseModule { id: string; title: string; body: string; minutes: number }
export interface CourseQuestion {
  id: string; type: QuestionType; prompt: string; options: PollOption[]; points: number; partial: boolean
  /** the key: only the owner and graders, or a learner once `reveal` allows it */
  correct?: string[]; explanation?: string; rubric?: string; model_answer?: string
  module_id?: string | null; suggested?: boolean
}
export type CourseStatus = 'draft' | 'published' | 'closed' | 'cancelled'
export type EnrollmentStatus = 'assigned' | 'in_progress' | 'awaiting_grade' | 'passed' | 'failed' | 'expired'
export type RevealMode = 'after_submit' | 'after_pass' | 'after_close' | 'never'
export interface AttemptQuestion {
  question_id: string; answer: string | string[] | undefined; max: number; points: number | null; correct?: boolean
  feedback?: string; suggestion?: { points: number; reason: string }
}
export interface CourseAttempt {
  id: string; course_id: string; user_id: string; number: number; status: 'needs_grading' | 'graded'; points: number | null
  max_points: number; percent: number | null; passed: boolean | null; graded_by: string | null; graded_at: string | null
  submitted_at: string; questions: AttemptQuestion[]; name?: string
}
export interface CourseEnrollmentView {
  id: string; user_id: string; name: string; status: EnrollmentStatus; modules_done: string[]; attempts_used: number
  best_percent: number | null; started_at: string | null; finished_at: string | null; certificate: string | null
  can_attempt?: boolean
}
export interface CourseStats {
  learners: number; assigned: number; in_progress: number; awaiting_grade: number; passed: number; failed: number; expired: number
  resolved: number; average_percent: number | null; pass_rate: number | null
}
export interface Course {
  id: string; extensyv_id: string; flow_step_id: string | null; title: string; summary: string; status: CourseStatus
  pass_percent: number; max_attempts: number; require_modules: boolean; reveal: RevealMode; due_at: string | null
  published_at: string | null; closed_at: string | null; content_hash: string; created_by: string; created_by_name: string | null
  learners: string[]; graders: string[]; has_quiz: boolean; max_points: number; is_grader: boolean; is_owner: boolean
  is_learner: boolean; modules: CourseModule[]; questions: CourseQuestion[]; question_count: number
  mine: CourseEnrollmentView | null; attempts: CourseAttempt[]; roster: CourseEnrollmentView[] | null
  suggested_questions: CourseQuestion[] | null; draft_questions?: CourseQuestion[] | null; pending_grading?: CourseAttempt[]
  stats: CourseStats | null
}
export interface QuestionInput {
  id?: string; type: QuestionType; prompt: string; points?: number; partial?: boolean; explanation?: string
  options?: { label: string; correct?: boolean }[]; answer?: boolean; rubric?: string; model_answer?: string
}
export interface CourseInput {
  title: string; summary?: string; modules: { title: string; body: string; minutes?: number }[]; questions?: QuestionInput[]
  pass_percent?: number; max_attempts?: number; require_modules?: boolean; reveal?: RevealMode; learners?: string[] | null
  graders?: string[]; due_at?: string | null; publish?: boolean
}
export interface Certificate {
  course_id: string; title: string; learner: string; issued_by: string | null; percent: number; issued_at: string
  content_hash: string; hash: string; valid: boolean; extensyv_id: string
}
export type SignatureStatus = 'open' | 'completed' | 'declined' | 'expired' | 'cancelled'
export interface Signer {
  user_id: string; name: string; role: string; state: 'pending' | 'queued' | 'signed' | 'declined'; at: string | null
  typed_name: string | null; seal: string | null; reason: string | null
}
export interface SignatureRequest {
  id: string; extensyv_id: string; flow_step_id: string | null; title: string; body: string; body_hash: string
  source: 'text' | 'minutes'; ordered: boolean; status: SignatureStatus; due_at: string | null; created_by: string
  created_by_name: string | null; created_at: string; closed_at: string | null; closed_reason: string
  evidence_hash: string | null; signers: Signer[]; is_signer: boolean; can_sign: boolean; my_state: Signer['state'] | null; signed: number
}
export interface SignatureCheck {
  request_id: string; ok: boolean; body_ok: boolean; evidence_ok: boolean; status: SignatureStatus; body_hash: string
  evidence_hash: string | null; reason: string | null
  signatures: { user_id: string; name: string | null; action: string | null; seal_ok: boolean; in_ledger: boolean; row_present: boolean; ledger_matches: boolean }[]
}
export interface SignatureInput {
  title: string; body?: string; source: 'text' | 'minutes'; signers: (string | { user_id: string; role?: string })[]
  ordered?: boolean; due_at?: string | null
}
export interface ExtensyvFollowups { extensyv_id: string; can_create: boolean; polls: Poll[]; courses: Course[]; signatures: SignatureRequest[] }
export interface MyFollowups {
  polls: { id: string; extensyv_id: string; extensyv_title: string; title: string; closes_at: string | null }[]
  signatures: { id: string; extensyv_id: string; extensyv_title: string; title: string; due_at: string | null }[]
  courses: { id: string; extensyv_id: string; extensyv_title: string; title: string; due_at: string | null; status: EnrollmentStatus }[]
  grading: { id: string; extensyv_id: string; extensyv_title: string; title: string; count: number }[]
  count: number
}