import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { Uploader } from './Documents'

// XMLHttpRequest stand-in: records the request and lets the test drive progress and completion.
class FakeXhr {
  static last: FakeXhr | null = null
  upload = { onprogress: null as ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null }
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  onabort: (() => void) | null = null
  status = 0
  responseText = ''
  statusText = ''
  withCredentials = false
  method = ''
  url = ''
  headers: Record<string, string> = {}
  body: FormData | null = null
  constructor() { FakeXhr.last = this }
  open(m: string, u: string) { this.method = m; this.url = u }
  setRequestHeader(k: string, v: string) { this.headers[k] = v }
  send(b: FormData) { this.body = b }
  abort() { this.onabort?.() }
  progress(loaded: number, total: number) { this.upload.onprogress?.({ lengthComputable: true, loaded, total }) }
  finish(status: number, body: unknown) { this.status = status; this.responseText = JSON.stringify(body); this.onload?.() }
}

beforeEach(() => { FakeXhr.last = null; vi.stubGlobal('XMLHttpRequest', FakeXhr) })
afterEach(() => vi.unstubAllGlobals())

describe('Uploader', () => {
  it('uploads a dropped file as multipart with its visibility, shows progress, then done', async () => {
    const done = vi.fn()
    render(<Uploader path="/api/extensyvs/m1/documents" visibilityChoices={['extensyv', 'private']} onUploaded={done} />)
    await userEvent.selectOptions(screen.getByTestId('upload-visibility'), 'private')
    const file = new File(['price sheet'], 'prices.txt', { type: 'text/plain' })
    fireEvent.drop(screen.getByTestId('dropzone'), { dataTransfer: { files: [file] } })
    const xhr = FakeXhr.last!
    expect(xhr.method).toBe('POST')
    expect(xhr.url).toBe('/api/extensyvs/m1/documents')
    expect(xhr.withCredentials).toBe(true)
    expect((xhr.body!.get('file') as File).name).toBe('prices.txt')
    expect(xhr.body!.get('visibility')).toBe('private')
    xhr.progress(50, 100)
    await waitFor(() => expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50'))
    xhr.finish(201, { id: 'd1', filename: 'prices.txt' })
    await waitFor(() => expect(screen.getByTestId('upload-job')).toHaveAttribute('data-state', 'done'))
    expect(done).toHaveBeenCalledWith(expect.objectContaining({ id: 'd1' }))
  })

  it('refuses a file over the limit without sending it', async () => {
    render(<Uploader path="/api/library/documents" maxBytes={10} />)
    await userEvent.upload(screen.getByTestId('file-input'), new File(['x'.repeat(20)], 'big.pdf'))
    expect(FakeXhr.last).toBeNull()
    expect(screen.getByRole('alert')).toHaveTextContent('Larger than 0 MB, the server limit.')
  })

  it('shows the server error when an upload fails', async () => {
    render(<Uploader path="/api/library/documents" />)
    await userEvent.upload(screen.getByTestId('file-input'), new File(['x'], 'a.exe'))
    expect(FakeXhr.last!.body!.get('visibility')).toBeNull() // the library takes no visibility field
    FakeXhr.last!.finish(422, { detail: 'Unsupported file type' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Unsupported file type')
  })
})
