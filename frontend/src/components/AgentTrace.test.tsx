import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ChannelMessage from './ChannelMessage'
import type { HarnessRun, Message } from '../types'

const run: HarnessRun = {
  engine: 'harness', seconds: 48.2, model_requests: 5, tool_calls: 7, web_searches: 2, web_fetches: 1,
  subagents: ['pricing'], sources: ['https://example.com/pricing/acme'],
  steps: [
    { kind: 'tool_call', tool: 'web_search', input: '{"queries":["acme crm price 2026"]}', id: '1', actor: 'agent', t: 1.2 },
    { kind: 'tool_result', tool: 'web_search', output: 'Acme lists $20k per seat\nmore text', error: false, id: '1', actor: 'agent', t: 2 },
    { kind: 'tool_call', tool: 'web_fetch', input: '{"url":"https://example.com/pricing/acme?x=1"}', id: '2', actor: 'agent', t: 3 },
    { kind: 'tool_result', tool: 'web_fetch', output: 'timeout', error: true, id: '2', actor: 'agent', t: 4 },
    { kind: 'subagent', label: 'pricing', actor: 'agent', t: 5 },
    { kind: 'tool_call', tool: 'mcp__extensyv__compare_costs', input: '{}', id: '3', actor: 'subagent:pricing', t: 6 },
    { kind: 'tool_call', tool: 'mcp__extensyv__check_terms', input: '{"label":"Acme","amount":240000,"term_months":18', id: '4', actor: 'agent', t: 7 },
    { kind: 'thinking', text: 'Acme is cheaper over the term.', actor: 'agent', t: 8 },
    { kind: 'tool_call', tool: 'grep', input: '{}', id: '5', actor: 'agent', t: 9 },
  ],
}

const msg = (metadata: Record<string, unknown>): Message => ({
  id: 'm1', seq: 1, extensyv_id: 'mn', decision_id: 'd1', actor_id: 'alice', actor_kind: 'agent', actor_name: 'Alice',
  iteration: 1, round: 1, kind: 'proposal', content: 'Back Acme.', metadata, created_at: '2026-01-01T10:00:00Z',
})

describe('agent trace on a message', () => {
  it('summarizes a full-agent run and expands into friendly steps and sources', async () => {
    render(<ChannelMessage m={msg({ agent: run })} />)
    expect(screen.getByTestId('agent-summary')).toHaveTextContent('Full agent · 48s · 7 tools · 2 searches · 1 page · 1 subagent')
    expect(screen.queryByTestId('agent-steps')).not.toBeInTheDocument()

    await userEvent.click(screen.getByTestId('agent-show-work'))
    const steps = within(screen.getByTestId('agent-steps'))
    expect(steps.getByText('Searched the web')).toBeInTheDocument()
    expect(steps.getByText(/acme crm price 2026/)).toBeInTheDocument()
    expect(steps.getByText('Read a page')).toBeInTheDocument()
    expect(steps.getByText(/example\.com\/pricing\/acme$/)).toBeInTheDocument()
    expect(steps.getByText('Computed costs').closest('li')).toHaveClass('pl-4')
    expect(steps.getByText('Computed costs').closest('li')).toHaveTextContent('pricing')
    // truncated JSON input still shows the key arguments
    expect(steps.getByText('Checked terms against constraints').closest('li')).toHaveTextContent('Acme · $240,000/yr · 18 mo')
    expect(steps.getByText('Tool failed').closest('[data-tone="error"]')).toBeInTheDocument()
    expect(steps.getByText(/Acme lists \$20k per seat more text/)).toBeInTheDocument()
    expect(steps.getByText('Acme is cheaper over the term.').closest('[data-tone="italic"]')).toBeInTheDocument()
    expect(steps.getByText('grep')).toBeInTheDocument()

    const link = within(screen.getByTestId('agent-sources')).getByRole('link')
    expect(link).toHaveAttribute('href', 'https://example.com/pricing/acme')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('notes a fallback to a single model call', () => {
    render(<ChannelMessage m={msg({ agent: { engine: 'llm', fallback_reason: 'agent timed out' } })} />)
    expect(screen.getByTestId('agent-fallback')).toHaveTextContent('Single model call (agent fallback: agent timed out)')
    expect(screen.queryByTestId('agent-trace')).not.toBeInTheDocument()
  })

  it('keeps a runtime stack trace out of the fallback line and puts it in the tooltip', () => {
    const reason = 'harness runtime failed to start: DeepSeek Harness runtime stdout closed exit code: 1 stderr tail: '
      + 'dash: fatal uncaught exception: Error: dsh: host preparation failed: No usable native binding found'
    render(<ChannelMessage m={msg({ agent: { engine: 'llm', fallback_reason: reason } })} />)
    const note = screen.getByTestId('agent-fallback')
    expect(note.textContent!.length).toBeLessThan(200)
    expect(note.textContent).not.toContain('native binding')
    expect(note).toHaveAttribute('title', reason)
  })

  it('shows nothing extra for the classic engine', () => {
    render(<ChannelMessage m={msg({})} />)
    expect(screen.queryByTestId('agent-trace')).not.toBeInTheDocument()
    expect(screen.queryByTestId('agent-fallback')).not.toBeInTheDocument()
  })
})
