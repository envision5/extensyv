import { Minus, Plus } from 'lucide-react'
import i18n from '../i18n'
import type { AgentRun, Message } from '../types'
import { KIND_TONE, clock, fullDate } from '../lib/format'
import AgentTrace from './AgentTrace'
import { Avatar, Badge, cn } from './ui'

/** The label of a message (or format entry) kind; unknown kinds read as themselves. */
export const kindLabel = (k: string) => i18n.t(`room.kind.${k}`, { defaultValue: k.replace(/_/g, ' ') })

/** "agent:alice" and "alice" both name Alice's agent. */
export const agentUserId = (actorId: string) => actorId.replace(/^agent:/, '')

function Body({ m }: { m: Message }) {
  if (m.kind === 'evidence') {
    return (
      <ul className="mt-1 space-y-1 text-base text-fg">
        {m.content.split('\n').filter((l) => l.trim()).map((l, i) => {
          const pro = l.startsWith('+')
          const con = l.startsWith('-')
          return (
            <li key={i} className="flex gap-2">
              {pro && <Plus aria-label={i18n.t('room.for')} className="mt-0.5 h-4 w-4 shrink-0 text-success" strokeWidth={1.75} />}
              {con && <Minus aria-label={i18n.t('room.against')} className="mt-0.5 h-4 w-4 shrink-0 text-danger" strokeWidth={1.75} />}
              <span className="min-w-0">{pro || con ? l.slice(1).trim() : l}</span>
            </li>
          )
        })}
      </ul>
    )
  }
  return <p className="mt-1 whitespace-pre-wrap text-base leading-6 text-fg">{m.content}</p>
}

/** One message in the Room: a byline (whose agent, which move, when) and the text. Humans sit on a tint. */
export default function ChannelMessage({ m }: { m: Message }) {
  if (m.actor_kind === 'system') {
    return (
      <div className="flex items-center gap-3 py-1" data-testid={`msg-${m.kind}`}>
        <span aria-hidden className="h-px flex-1 bg-border" />
        <p className={cn('max-w-[80%] text-center text-sm', m.kind === 'convergence' ? 'text-fg' : 'text-muted')}>{m.content}</p>
        <span aria-hidden className="h-px flex-1 bg-border" />
      </div>
    )
  }
  const agent = m.actor_kind === 'agent'
  const human = m.actor_kind === 'human'
  const run = agent ? (m.metadata?.agent as AgentRun | undefined) : undefined
  return (
    <article
      className={cn('flex gap-3 rounded-lg px-3 py-3', human ? 'border border-border bg-subtle' : '')}
      data-testid={`msg-${m.kind}`} data-actor={m.actor_kind}
    >
      <Avatar name={m.actor_name} agent={agent} userId={agentUserId(m.actor_id)} size="md" />
      <div className="min-w-0 flex-1">
        <header className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-base font-medium text-fg">{agent ? i18n.t('room.agentOf', { name: m.actor_name }) : m.actor_name}</span>
          {human && <Badge dot={false}>{i18n.t('room.human')}</Badge>}
          <Badge tone={KIND_TONE[m.kind] ?? 'neutral'}>{kindLabel(m.kind)}</Badge>
          <time className="ml-auto text-xs text-faint tabular-nums" dateTime={m.created_at} title={fullDate(m.created_at)}>{clock(m.created_at)}</time>
        </header>
        <Body m={m} />
        {run && typeof run === 'object' && <AgentTrace run={run} />}
      </div>
    </article>
  )
}
