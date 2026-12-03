import { act, render, screen } from '@testing-library/react'
import { applyAgentEvent, getWorkingAgents, resetWorkingAgents } from './agentWork'
import { keysFor } from './live'
import AgentsWorking from '../components/AgentsWorking'
import type { AgentStep } from '../types'

const base = { extensyv_id: 'm1', decision_id: 'd1', user_id: 'alice', station: 'evidence' as const }
const call = (i: number): AgentStep => ({ kind: 'tool_call', tool: 'web_search', input: `{"queries":["q${i}"]}`, id: String(i), actor: 'agent', t: i })
const names: Record<string, string> = { alice: 'Alice Chen' }

describe('working agents store', () => {
  afterEach(() => resetWorkingAgents())

  it('adds an agent on start, keeps its last 5 steps, and removes it on end', () => {
    render(<AgentsWorking decisionId="d1" nameOf={(u) => names[u] ?? u} />)
    expect(screen.queryByTestId('agents-working')).not.toBeInTheDocument()

    act(() => { applyAgentEvent({ type: 'agent_working', state: 'start', ...base }) })
    expect(getWorkingAgents()).toHaveLength(1)
    const card = screen.getByTestId('working-alice')
    expect(card).toHaveTextContent("Alice Chen's agent")
    expect(card).toHaveTextContent('gathering evidence')
    expect(screen.getByTestId('working-elapsed')).toHaveTextContent('0s')

    act(() => { for (let i = 1; i <= 7; i++) applyAgentEvent({ type: 'agent_step', ...base, step: call(i) }) })
    expect(getWorkingAgents()[0].steps.map((s) => s.t)).toEqual([3, 4, 5, 6, 7])
    expect(screen.getAllByTestId('agent-step')).toHaveLength(5)
    expect(screen.getAllByText('Searched the web')).toHaveLength(5)
    expect(card).toHaveTextContent('q7')
    expect(card).not.toHaveTextContent('q2')

    // other decisions do not show up in this room thread
    act(() => { applyAgentEvent({ type: 'agent_working', state: 'start', ...base, decision_id: 'd2', user_id: 'bob' }) })
    expect(screen.queryByTestId('working-bob')).not.toBeInTheDocument()

    act(() => { applyAgentEvent({ type: 'agent_working', state: 'end', ...base }) })
    expect(screen.queryByTestId('working-alice')).not.toBeInTheDocument()
    expect(getWorkingAgents().map((w) => w.user_id)).toEqual(['bob'])
  })

  it('refreshes the thread when an agent finishes', () => {
    expect(keysFor({ type: 'agent_working', state: 'end', ...base })).toEqual([['messages', 'd1']])
    expect(keysFor({ type: 'agent_working', state: 'start', ...base })).toEqual([])
    expect(keysFor({ type: 'agent_step', ...base, step: call(1) })).toEqual([])
  })
})
