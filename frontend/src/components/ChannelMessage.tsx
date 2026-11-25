import type { AgentRun, Message } from '../types'
import { KIND_TONE, clock } from '../lib/format'
import AgentTrace from './AgentTrace'
import { Avatar, Badge, cn } from './ui'

function Body({ m }: { m: Message }) {
  if (m.kind === 'evidence') {
    return (
      <ul className="mt-1 space-y-1 text-body text-ink">
        {m.content.split('\n').map((l, i) => (
          <li key={i} className={cn(l.startsWith('+') && 'text-approve', l.startsWith('-') && 'text-accent')}>{l}</li>
        ))}
      </ul>
    )
  }
  return <p className="mt-1 whitespace-pre-wrap text-body leading-relaxed text-ink">{m.content}</p>
}

/** One message in the Room: no bubbles, a byline and the text. Humans are set apart on a sunken wash. */
export default function ChannelMessage({ m }: { m: Message }) {
  if (m.actor_kind === 'system') {
    return (
      <p
        className={cn('py-1 text-center text-caption', m.kind === 'convergence' ? 'text-ink' : 'text-muted')}
        data-testid={`msg-${m.kind}`}
      >
        {m.content}
      </p>
    )
  }
  const agent = m.actor_kind === 'agent'
  const human = m.actor_kind === 'human'
  const run = agent ? (m.metadata?.agent as AgentRun | undefined) : undefined
  return (
    <article
      className={cn('flex gap-4', human && '-mx-4 rounded-md bg-sunken px-4 py-4')}
      data-testid={`msg-${m.kind}`} data-actor={m.actor_kind}
    >
      <Avatar name={m.actor_name} agent={agent} />
      <div className="min-w-0 flex-1">
        <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span className="text-body font-semibold text-ink">{agent ? `${m.actor_name}'s agent` : m.actor_name}</span>
          {human && <Badge tone="ink" dot={false}>Human</Badge>}
          <Badge tone={KIND_TONE[m.kind] ?? 'neutral'}>{m.kind === 'directive' ? 'guidance' : m.kind}</Badge>
          <time className="ml-auto text-caption text-muted tabular-nums" dateTime={m.created_at}>{clock(m.created_at)}</time>
        </header>
        <Body m={m} />
        {run && typeof run === 'object' && <AgentTrace run={run} />}
      </div>
    </article>
  )
}