import { useState } from 'react'
import type { AgentRun, AgentStep } from '../types'
import { describeStep, duration, hostPath, runSummary } from '../lib/agentSteps'
import { cn } from './ui'

/** One step as a single line: friendly label + key argument; subagent steps are indented under their label. */
export function StepLine({ step, showTime = true }: { step: AgentStep; showTime?: boolean }) {
  const v = describeStep(step)
  return (
    <li className={cn('flex gap-2 text-xs', v.subagent && 'pl-4')} data-testid="agent-step" data-kind={step.kind}>
      {showTime && <span className="w-10 shrink-0 text-right tabular-nums text-slate-400">{duration(step.t ?? 0)}</span>}
      <span className={cn(
        'min-w-0 break-words',
        v.tone === 'normal' && 'text-slate-700',
        v.tone === 'muted' && 'truncate text-slate-400',
        v.tone === 'italic' && 'italic text-slate-500',
        v.tone === 'error' && 'text-red-700',
      )}>
        {v.subagent && <span className="mr-1 rounded bg-slate-100 px-1 text-[10px] font-medium not-italic text-slate-500">{v.subagent}</span>}
        <span className={cn(v.tone === 'normal' && 'font-medium')}>{v.label}</span>
        {v.detail && <span className={cn(v.tone === 'normal' ? 'text-slate-500' : '')}> {v.detail}</span>}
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
      <p className="mt-2 text-xs text-slate-400" data-testid="agent-fallback">
        Single model call (agent fallback: {run.fallback_reason || 'unknown'})
      </p>
    )
  }
  if (run.engine !== 'harness') return null
  const steps = run.steps ?? []
  const sources = run.sources ?? []
  return (
    <div className="mt-2 border-t border-slate-100 pt-1.5" data-testid="agent-trace">
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span data-testid="agent-summary">{runSummary(run)}</span>
        {(steps.length > 0 || sources.length > 0) && (
          <button
            type="button" className="font-medium text-indigo-600 hover:underline" aria-expanded={open}
            onClick={() => setOpen(!open)} data-testid="agent-show-work"
          >
            {open ? 'Hide work' : 'Show work'}
          </button>
        )}
      </div>
      {open && (
        <div className="mt-2 space-y-2">
          {steps.length > 0 && <ol className="space-y-1" data-testid="agent-steps">{steps.map((s, i) => <StepLine key={i} step={s} />)}</ol>}
          {sources.length > 0 && (
            <div className="text-xs">
              <div className="font-medium text-slate-600">Sources</div>
              <ul className="mt-0.5 space-y-0.5" data-testid="agent-sources">
                {sources.map((u) => (
                  <li key={u} className="truncate">
                    <a href={u} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline">{hostPath(u)}</a>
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
