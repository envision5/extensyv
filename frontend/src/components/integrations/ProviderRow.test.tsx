import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { ProviderRow, connState } from './ProviderRow'
import type { ProviderConnection } from '../../types'

const conn = (over: Partial<ProviderConnection>): ProviderConnection => ({
  provider: 'jira', label: 'Jira', kinds: ['tracker'], configured: true, connected: false, status: null, account_label: null,
  scopes: [], last_error: null, connected_at: null, connected_by: null, ...over,
})
const row = (p: ProviderConnection, on = { connect: vi.fn(), disconnect: vi.fn() }) => {
  render(<ul><ProviderRow p={p} onConnect={on.connect} onDisconnect={on.disconnect} /></ul>)
  return on
}

describe('integration status rows', () => {
  it('derives the state from configured / connected / status', () => {
    expect(connState(conn({ configured: false }))).toBe('not_configured')
    expect(connState(conn({}))).toBe('available')
    expect(connState(conn({ connected: true, status: 'active' }))).toBe('connected')
    expect(connState(conn({ status: 'error' }))).toBe('error')
    expect(connState(conn({ provider: 'teams', configured: false }))).toBe('available') // an org may bring its own bot
  })

  it('"Not configured" names the environment variables and cannot connect', () => {
    row(conn({ provider: 'slack', label: 'Slack', kinds: ['chat'], configured: false }))
    const r = screen.getByTestId('provider-slack')
    expect(within(r).getByTestId('provider-state')).toHaveTextContent('Not configured')
    expect(within(r).getByTestId('not-configured')).toHaveTextContent('SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, SLACK_SIGNING_SECRET')
    expect(within(r).getByTestId('connect-slack')).toBeDisabled()
  })

  it('connects an available provider', async () => {
    const on = row(conn({}))
    await userEvent.click(screen.getByTestId('connect-jira'))
    expect(on.connect).toHaveBeenCalled()
  })

  it('shows the account and disconnects after confirming', async () => {
    const on = row(conn({ connected: true, status: 'active', account_label: 'acme.atlassian.net', connected_at: '2026-01-01T00:00:00Z' }))
    expect(screen.getByTestId('provider-state')).toHaveTextContent('Connected')
    expect(screen.getByText('acme.atlassian.net')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('disconnect-jira'))
    expect(on.disconnect).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Disconnect' }))
    expect(on.disconnect).toHaveBeenCalled()
  })

  it('asks Teams for the tenant before connecting', async () => {
    const on = row(conn({ provider: 'teams', label: 'Microsoft Teams', kinds: ['chat'], configured: true }))
    await userEvent.click(screen.getByTestId('connect-teams'))
    await userEvent.type(screen.getByLabelText('Tenant ID'), 'tenant-123')
    await userEvent.click(screen.getByTestId('teams-connect'))
    expect(on.connect).toHaveBeenCalledWith({ tenant_id: 'tenant-123', app_id: undefined, app_password: undefined })
  })

  it('shows the last error of a broken connection', () => {
    row(conn({ status: 'error', last_error: 'token revoked' }))
    expect(screen.getByTestId('provider-state')).toHaveTextContent('Needs attention')
    expect(screen.getByText('token revoked')).toBeInTheDocument()
    expect(screen.getByTestId('connect-jira')).toHaveTextContent('Reconnect')
  })
})
