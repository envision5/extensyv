import type { AgentStation, AgentStep, HarnessRun } from '../types'

export const STATION_LABEL: Record<AgentStation, string> = {
  proposal: 'forming a position',
  evidence: 'gathering evidence',
  objection: 'objecting',
}

const TOOL_LABEL: Record<string, string> = {
  web_search: 'Searched the web',
  web_fetch: 'Read a page',
  subagent: 'Delegated to a subagent',
  todo_write: 'Planned',
  compare_costs: 'Computed costs',
  check_terms: 'Checked terms against constraints',
  search_precedents: 'Looked up precedents',
  get_decision_context: 'Read the latest discussion',
  get_my_mandate: 'Re-read the mandate',
}

const MCP_PREFIX = 'mcp__meenoe__'
export const shortTool = (tool: string) => (tool.startsWith(MCP_PREFIX) ? tool.slice(MCP_PREFIX.length) : tool)

/** Friendly name for a tool; unknown tools keep their raw name. */
export function toolLabel(tool: string): string {
  return TOOL_LABEL[shortTool(tool)] ?? tool
}

/** Tool inputs arrive as JSON strings that may be truncated: parse when possible, otherwise pull out simple
 * string fields with a pattern so a cut-off input still shows its key argument. */
function parseInput(input: string): Record<string, unknown> {
  try {
    const v = JSON.parse(input)
    return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {}
  } catch {
    const out: Record<string, unknown> = {}
    for (const m of input.matchAll(/"(\w+)"\s*:\s*(?:"((?:[^"\\]|\\.)*)"?|(-?\d+(?:\.\d+)?)|\[\s*"((?:[^"\\]|\\.)*))/g)) {
      out[m[1]] = m[2] ?? (m[3] != null ? Number(m[3]) : m[4] != null ? [m[4]] : undefined)
    }
    return out
  }
}

const str = (v: unknown) => (typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '')

/** "example.com/path" for a URL; the raw text if it does not parse. */
export function hostPath(url: string): string {
  try {
    const u = new URL(url)
    return u.host + (u.pathname === '/' ? '' : u.pathname)
  } catch {
    return url
  }
}

/** The key argument of a tool call, shown next to its label. */
export function toolDetail(tool: string, input: string): string {
  const a = parseInput(input)
  switch (shortTool(tool)) {
    case 'web_search': {
      const q = Array.isArray(a.queries) ? a.queries.map(str).filter(Boolean) : [str(a.query)].filter(Boolean)
      return q.map((x) => `“${x}”`).join(', ')
    }
    case 'web_fetch':
      return a.url ? hostPath(str(a.url)) : ''
    case 'subagent':
      return str(a.description) || str(a.label) || str(a.task)
    case 'check_terms': {
      const parts = [str(a.label)]
      if (a.amount != null && a.amount !== '') parts.push(`$${Number(a.amount).toLocaleString('en-US')}/yr`)
      if (a.term_months != null && a.term_months !== '') parts.push(`${str(a.term_months)} mo`)
      return parts.filter(Boolean).join(' · ')
    }
    case 'search_precedents':
      return str(a.query)
    default:
      return ''
  }
}

const oneLine = (s: string, max = 140) => {
  const t = s.replace(/\s+/g, ' ').trim()
  return t.length > max ? `${t.slice(0, max)}…` : t
}

export interface StepView {
  label: string
  detail?: string
  tone: 'normal' | 'muted' | 'italic' | 'error'
  /** subagent label when a subagent took the step */
  subagent?: string
}

/** How one step reads in a trace or in the live panel. */
export function describeStep(s: AgentStep): StepView {
  const subagent = s.actor?.startsWith('subagent:') ? s.actor.slice('subagent:'.length) : undefined
  switch (s.kind) {
    case 'tool_call':
      return { label: toolLabel(s.tool), detail: toolDetail(s.tool, s.input) || undefined, tone: 'normal', subagent }
    case 'tool_result':
      return { label: s.error ? 'Tool failed' : '', detail: oneLine(s.output || '(no output)'), tone: s.error ? 'error' : 'muted', subagent }
    case 'subagent':
      return { label: 'Started a subagent', detail: s.label, tone: 'normal', subagent }
    case 'message':
      return { label: oneLine(s.text, 300), tone: 'italic', subagent }
    case 'thinking':
      return { label: oneLine(s.text, 300), tone: 'italic', subagent }
    case 'retry':
      return { label: `Retrying (${s.attempt}/${s.of})`, detail: s.reason, tone: 'muted', subagent }
    case 'error':
      return { label: `Error${s.code ? ` (${s.code})` : ''}`, detail: s.message, tone: 'error', subagent }
    default:
      return { label: (s as { kind: string }).kind, tone: 'muted', subagent }
  }
}

export function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** "Full agent · 48s · 7 tools · 2 searches · 1 page · 1 subagent" (zero counts other than tools are left out). */
export function runSummary(r: HarnessRun): string {
  const parts = ['Full agent', duration(r.seconds), plural(r.tool_calls ?? 0, 'tool', 'tools')]
  if (r.web_searches) parts.push(plural(r.web_searches, 'search', 'searches'))
  if (r.web_fetches) parts.push(plural(r.web_fetches, 'page', 'pages'))
  const subs = r.subagents?.length ?? 0
  if (subs) parts.push(plural(subs, 'subagent', 'subagents'))
  return parts.join(' · ')
}
