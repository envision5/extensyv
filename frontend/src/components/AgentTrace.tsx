import { useState } from 'react'
import {
  Calculator, ChevronDown, CircleAlert, CornerDownRight, FileText, GitBranch, Globe, History, ListChecks,
  MessageSquare, RotateCcw, Scale, Search, Wrench, type LucideIcon,
} from 'lucide-react'
import type { AgentRun, AgentStep } from '../types'
import { describeStep, duration, hostPath, runSummary, shortTool } from '../lib/agentSteps'
import { cn } from './ui'

const TOOL_ICON: Record<string, LucideIcon> = {
  web_search: Search,
  web_fetch: Globe,
  subagent: GitBranch,
  todo_write: ListChecks,
  compare_costs: Calculator,
  check_terms: Scale,
  search_precedents: History,
  get_decision_context: MessageSquare,
  get_my_mandate: FileText,
}

function stepIcon(s: AgentStep): LucideIcon | null {
  switch (s.kind) {
    case 'tool_call': return TOOL_ICON[shortTool(s.tool)] ?? Wrench
    case 'tool_result': return s.error ? CircleAlert : CornerDownRight
    case 'subagent': return GitBranch
    case 'retry': return RotateCcw
    case 'error': return CircleAlert
    default: return null
  }
}

/** One step as a single quiet line: tool icon, friendly label, key argument; subagent steps are indented. */
export function StepLine({ step, showTime = true }: { step: AgentStep; showTime?: boolean }) {
  const v = describeStep(step)
  const Icon = stepIcon(step)
  return (
    <li className={cn('flex gap-2 text-caption', v.subagent && 'pl-4')} data-testid="agent-step" data-kind={step.kind}>
      {showTime && <span className="w-8 shrink-0 text-right text-micro leading-[1.5rem] text-muted tabular-nums">{duration(step.t ?? 0)}</span>}
      <span aria-hidden className="flex h-6 w-4 shrink-0 items-center justify-center">
        {Icon && <Icon className={cn('h-4 w-4', v.tone === 'error' ? 'text-accent' : 'text-muted')} strokeWidth={1.75} />}
      </span>
      <span
        data-tone={v.tone}
        className={cn(
          'min-w-0 py-[2px] break-words',
          v.tone === 'normal' && 'text-ink',
          v.tone === 'muted' && 'truncate text-muted',
          v.tone === 'italic' && 'italic text-muted',
          v.tone === 'error' && 'text-accent',
        )}
      >
        {v.subagent && <span className="mr-1 rounded-sm bg-sunken px-1 text-micro font-medium not-italic text-muted">{v.subagent}</span>}
        {v.label && <span className={cn(v.tone === 'normal' && 'font-medium')}>{v.label}</span>}
        {v.detail && <span className={cn(v.tone === 'normal' && 'text-muted')}> {v.detail}</span>}
      </span>
    </li>
  )
}

/** How an agent message was produced: a summary line for full-agent runs with an expandable trace and
 * sources, or a note when the full agent fell back to a single model call. */
export default function AgentTrace({ run }: { run: AgentRun }) {
  const [open, setOpen] = useState(false)
  if (run.engine === 'llm') {
    return (
      <p className="mt-2 text-caption text-muted" data-testid="agent-fallback">
        Single model call (agent fallback: {run.fallback_reason || 'unknown'})
      </p>
    )
  }
  if (run.engine !== 'harness') return null
  const steps = run.steps ?? []
  const sources = run.sources ?? []
  return (
    <div className="mt-2" data-testid="agent-trace">
      <div className="flex flex-wrap items-center gap-x-4 text-caption text-muted">
        <span className="tabular-nums" data-testid="agent-summary">{runSummary(run)}</span>
        {(steps.length > 0 || sources.length > 0) && (
          <button
            type="button" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="agent-show-work"
            className="-mx-2 inline-flex min-h-11 items-center gap-1 rounded-md px-2 font-medium text-accent hover:bg-sunken"
          >
            {open ? 'Hide work' : 'Show work'}
            <ChevronDown aria-hidden className={cn('h-4 w-4 transition-transform', open && 'rotate-180')} strokeWidth={1.75} />
          </button>
        )}
      </div>
      {open && (
        <div className="mt-2 space-y-4 border-t border-rule pt-2">
          {steps.length > 0 && <ol className="space-y-1" data-testid="agent-steps">{steps.map((s, i) => <StepLine key={i} step={s} />)}</ol>}
          {sources.length > 0 && (
            <div className="text-caption">
              <div className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">Sources</div>
              <ul className="mt-1 space-y-1" data-testid="agent-sources">
                {sources.map((u) => (
                  <li key={u} className="flex items-center gap-2 truncate">
                    <Globe aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.75} />
                    <a href={u} target="_blank" rel="noopener noreferrer" className="truncate font-mono text-micro text-ink underline decoration-rule underline-offset-4 hover:decoration-accent">{hostPath(u)}</a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
