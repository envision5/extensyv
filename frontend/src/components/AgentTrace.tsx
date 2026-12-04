import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Brain, Calculator, ChevronRight, CircleAlert, CornerDownRight, FileText, GitBranch, Globe, History, ListChecks,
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
    case 'thinking': case 'message': return Brain
    default: return null
  }
}

/** One step as a single quiet line: elapsed time, tool icon, friendly label, key argument; subagent steps indent. */
export function StepLine({ step, showTime = true }: { step: AgentStep; showTime?: boolean }) {
  const v = describeStep(step)
  const Icon = stepIcon(step)
  return (
    <li className={cn('flex gap-2 text-sm leading-5', v.subagent && 'pl-4')} data-testid="agent-step" data-kind={step.kind}>
      {showTime && <span className="w-9 shrink-0 text-right font-mono text-xs leading-5 text-faint tabular-nums">{duration(step.t ?? 0)}</span>}
      <span aria-hidden className="flex h-5 w-4 shrink-0 items-center justify-center">
        {Icon && <Icon className={cn('h-3.5 w-3.5', v.tone === 'error' ? 'text-danger' : 'text-faint')} strokeWidth={1.5} />}
      </span>
      <span
        data-tone={v.tone}
        className={cn(
          'min-w-0 break-words',
          v.tone === 'normal' && 'text-fg',
          v.tone === 'muted' && 'truncate text-muted',
          v.tone === 'italic' && 'italic text-muted',
          v.tone === 'error' && 'text-danger',
        )}
      >
        {v.subagent && <span className="mr-1.5 rounded-sm bg-subtle px-1 font-mono text-xs not-italic text-muted">{v.subagent}</span>}
        {v.label && <span className={cn(v.tone === 'normal' && 'font-medium')}>{v.label}</span>}
        {v.detail && <span className={cn(v.tone === 'normal' && 'text-muted')}> {v.detail}</span>}
      </span>
    </li>
  )
}

/** How an agent message was produced: a summary line for full-agent runs that expands into an indented activity log
 * with its sources, or a note when the full agent fell back to a single model call. */
export default function AgentTrace({ run }: { run: AgentRun }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (run.engine === 'llm') {
    // The reason can carry a whole runtime stack trace. Keep the line readable and put the detail in the tooltip:
    // a person needs to know the full agent did not run, not which native binding failed.
    const reason = run.fallback_reason || t('common.unknown').toLowerCase()
    const brief = reason.length > 90 ? `${reason.slice(0, 87).trimEnd()}…` : reason
    return (
      <p className="mt-2 text-xs text-muted" data-testid="agent-fallback" title={reason}>
        {t('agent.fallback', { reason: brief })}
      </p>
    )
  }
  if (run.engine !== 'harness') return null
  const steps = run.steps ?? []
  const sources = run.sources ?? []
  return (
    <div className="mt-2" data-testid="agent-trace">
      <div className="flex flex-wrap items-center gap-x-3 text-xs text-muted">
        {(steps.length > 0 || sources.length > 0) && (
          <button
            type="button" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="agent-show-work"
            className="-ml-1 inline-flex h-6 items-center gap-0.5 rounded-sm px-1 font-medium text-fg hover:bg-hover pointer-coarse:h-11"
          >
            <ChevronRight aria-hidden className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-90')} strokeWidth={1.75} />
            {open ? t('agent.hideWork') : t('agent.showWork')}
          </button>
        )}
        <span className="tabular-nums" data-testid="agent-summary">{runSummary(run)}</span>
      </div>
      {open && (
        <div className="mt-2 ml-1.5 space-y-3 border-l border-border pl-3">
          {steps.length > 0 && <ol className="space-y-0.5" data-testid="agent-steps">{steps.map((s, i) => <StepLine key={i} step={s} />)}</ol>}
          {sources.length > 0 && (
            <div className="text-sm">
              <div className="text-xs font-medium text-muted">{t('agent.sources')}</div>
              <ul className="mt-1 space-y-0.5" data-testid="agent-sources">
                {sources.map((u) => (
                  <li key={u} className="flex items-center gap-2 truncate">
                    <Globe aria-hidden className="h-3.5 w-3.5 shrink-0 text-faint" strokeWidth={1.5} />
                    <a href={u} target="_blank" rel="noopener noreferrer" className="truncate font-mono text-xs text-fg underline decoration-border-strong underline-offset-4 hover:decoration-fg">{hostPath(u)}</a>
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
