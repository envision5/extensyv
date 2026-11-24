import type { AgentRun, Message } from '../types'
import { KIND_STYLE, clock } from '../lib/format'
import AgentTrace from './AgentTrace'
import { Avatar, cn } from './ui'

function Body({ m }: { m: Message }) {
  if (m.kind === 'evidence') {
    return (
      <ul className="mt-1 space-y-0.5 text-sm">
        {m.content.split('\n').map((l, i) => (
          <li key={i} className={cn(l.startsWith('+') && 'text-emerald-800', l.startsWith('-') && 'text-red-800')}>{l}</li>
        ))}
      </ul>
    )
  }
  return <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-slate-800">{m.content}</p>
}

export default function ChannelMessage({ m }: { m: Message }) {
  if (m.actor_kind === 'system') {
    return (
      <div className={cn('mx-auto max-w-2xl rounded-full px-3 py-1 text-center text-xs', m.kind === 'convergence' ? 'bg-slate-100 text-slate-600' : 'text-slate-500')} data-testid={`msg-${m.kind}`}>
        {m.content}
      </div>
    )
  }
  const agent = m.actor_kind === 'agent'
  const run = agent ? (m.metadata?.agent as AgentRun | undefined) : undefined
  return (
    <div className="flex gap-3" data-testid={`msg-${m.kind}`} data-actor={m.actor_kind}>
      <Avatar name={m.actor_name} agent={agent} />
      <div className={cn('min-w-0 flex-1 rounded-xl px-3.5 py-2.5 ring-1', m.actor_kind === 'human' ? 'bg-violet-50 ring-violet-200' : 'bg-white ring-slate-200')}>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-slate-900">{agent ? `${m.actor_name}'s agent` : m.actor_name}</span>
          {!agent && <span className="rounded bg-violet-600 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-white">human</span>}
          <span className={cn('rounded-full px-2 py-0.5 font-medium ring-1 ring-inset', KIND_STYLE[m.kind] ?? KIND_STYLE.system)}>
            {m.kind === 'directive' ? 'guidance' : m.kind}
          </span>
          <span className="ml-auto text-slate-400">{clock(m.created_at)}</span>
        </div>
        <Body m={m} />
        {run && typeof run === 'object' && <AgentTrace run={run} />}
      </div>
    </div>
  )
}