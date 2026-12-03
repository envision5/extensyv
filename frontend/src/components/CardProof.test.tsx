import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { ApiError } from '../api/client'
import { Assurance, LiveRequest } from './CardProof'

afterEach(() => vi.restoreAllMocks())

describe('Assurance', () => {
  it('lists what is checked for every card, and verifies the record when asked', async () => {
    const verify = vi.spyOn(api, 'verifyLedger').mockResolvedValue({ ok: true, events: 12, broken_at: null })
    render(<Assurance extensyvId="m1" />)
    expect(screen.getByText(/checked in code before an option is admitted/)).toBeInTheDocument()
    expect(screen.getByText(/Only a person closes this decision/)).toBeInTheDocument()
    expect(screen.getByTestId('assurance-result')).toBeEmptyDOMElement() // nothing is claimed until it is checked
    await userEvent.click(screen.getByTestId('assurance-verify'))
    await waitFor(() => expect(screen.getByTestId('assurance-result')).toHaveTextContent('Chain verified'))
    expect(screen.getByTestId('assurance-result')).toHaveTextContent('12')
    expect(verify).toHaveBeenCalledWith('m1')
  })

  it('shows a broken record as broken, with the reason the server gives', async () => {
    vi.spyOn(api, 'verifyLedger').mockResolvedValue({ ok: false, events: 9, broken_at: null, reason: 'truncated' })
    render(<Assurance extensyvId="m1" />)
    await userEvent.click(screen.getByTestId('assurance-verify'))
    await waitFor(() => expect(screen.getByTestId('assurance-result')).toHaveTextContent(/newest entries were removed/))
    expect(screen.getByTestId('assurance-result')).not.toHaveTextContent('Chain verified')
  })

  it('shows a failed check as an error, not as a pass', async () => {
    vi.spyOn(api, 'verifyLedger').mockRejectedValue(new ApiError(0, 'Extensyv could not reach the server.'))
    render(<Assurance extensyvId="m1" />)
    await userEvent.click(screen.getByTestId('assurance-verify'))
    await waitFor(() => expect(screen.getByTestId('assurance-result')).toHaveTextContent('could not reach the server'))
    expect(screen.getByTestId('assurance-result')).not.toHaveTextContent('Chain verified')
  })
})

describe('LiveRequest', () => {
  it('needs a reason, sends it for this decision, and says it was asked', async () => {
    const ask = vi.spyOn(api, 'requestLive').mockResolvedValue({ suggested_minutes: 20, attendee_ids: ['a', 'b'] })
    render(<LiveRequest extensyvId="m1" decisionId="d1" />)
    await userEvent.click(screen.getByTestId('live-open'))
    expect(screen.getByTestId('live-send')).toBeDisabled()
    await userEvent.type(screen.getByTestId('live-reason'), '  We keep talking past each other.  ')
    await userEvent.click(screen.getByTestId('live-send'))
    await waitFor(() => expect(screen.getByTestId('live-sent')).toBeInTheDocument())
    expect(ask).toHaveBeenCalledWith('m1', 'd1', 'We keep talking past each other.')
  })

  it('keeps the form open and shows the server message when the request is refused', async () => {
    vi.spyOn(api, 'requestLive').mockRejectedValue(new ApiError(409, 'You have already asked for a live conversation about this.'))
    render(<LiveRequest extensyvId="m1" decisionId="d1" />)
    await userEvent.click(screen.getByTestId('live-open'))
    await userEvent.type(screen.getByTestId('live-reason'), 'again')
    await userEvent.click(screen.getByTestId('live-send'))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('already asked'))
    expect(screen.queryByTestId('live-sent')).not.toBeInTheDocument()
  })
})
