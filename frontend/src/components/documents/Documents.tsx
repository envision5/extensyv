import { Fragment, useCallback, useId, useRef, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  CircleAlert, CircleCheck, CloudDownload, Download, Eye, FileText, Folder, Globe, Lock, Search, Trash2, Upload, Users, X,
} from 'lucide-react'
import { MAX_UPLOAD_BYTES, api, isMissing, optional, uploadDocument } from '../../api/client'
import { num } from '../../lib/format'
import type { DocumentPreview, DriveFile, ImportResult, LibraryDocument } from '../../types'
import {
  Badge, Button, ButtonAnchor, ConfirmButton, DataTable, Dialog, EmptyState, ErrorNote, IconButton, Input, Loading, Progress,
  RelTime, Select, cn, useToast, type Column,
} from '../ui'

export const fileSize = (b: number | null | undefined) =>
  b == null ? '—' : b >= 1_000_000 ? `${num(b / 1_000_000, { maximumFractionDigits: 1 })} MB` : `${num(Math.max(1, Math.round(b / 1000)))} KB`

export function VisibilityChip({ v }: { v: string }) {
  const { t } = useTranslation()
  const icon = v === 'private' ? Lock : v === 'org' ? Globe : Users
  return <Badge icon={icon} data-testid="visibility">{t(`documents.visibility.${v}`, { defaultValue: v })}</Badge>
}

/* ---------------------------------------------------------------- upload */

interface Job { id: number; name: string; size: number; progress: number; state: 'uploading' | 'done' | 'failed'; error?: string; abort?: () => void }

/** Drag and drop (or pick) files; each uploads with its own progress bar. Files over the server limit are refused here. */
export function Uploader({ path, visibilityChoices, onUploaded, maxBytes = MAX_UPLOAD_BYTES }: {
  path: string
  /** extensyv | private for an Extensyv; omit for the library (org) */
  visibilityChoices?: ('extensyv' | 'private')[]
  onUploaded?: (d: LibraryDocument) => void
  maxBytes?: number
}) {
  const { t } = useTranslation()
  const inputId = useId()
  const input = useRef<HTMLInputElement>(null)
  const next = useRef(1)
  const [over, setOver] = useState(false)
  const [visibility, setVisibility] = useState<string>(visibilityChoices?.[0] ?? 'org')
  const [jobs, setJobs] = useState<Job[]>([])
  const patch = (id: number, p: Partial<Job>) => setJobs((xs) => xs.map((j) => (j.id === id ? { ...j, ...p } : j)))
  const start = useCallback((files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const id = next.current++
      if (file.size > maxBytes) {
        setJobs((xs) => [...xs, { id, name: file.name, size: file.size, progress: 0, state: 'failed', error: t('documents.upload.tooLarge', { mb: Math.floor(maxBytes / 1_000_000) }) }])
        continue
      }
      const fields: Record<string, string> = visibilityChoices ? { visibility } : {}
      const up = uploadDocument(path, file, fields, (f) => patch(id, { progress: f }))
      setJobs((xs) => [...xs, { id, name: file.name, size: file.size, progress: 0, state: 'uploading', abort: up.abort }])
      up.promise.then(
        (d) => { patch(id, { state: 'done', progress: 1 }); onUploaded?.(d) },
        (e: Error) => patch(id, { state: 'failed', error: e.message }),
      )
    }
  }, [maxBytes, path, visibility, visibilityChoices, onUploaded, t])
  return (
    <div className="space-y-3" data-testid="uploader">
      <div
        onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); if (e.dataTransfer.files.length) start(e.dataTransfer.files) }}
        data-testid="dropzone" data-over={over || undefined}
        className={cn('flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-4 py-6 text-center transition-colors',
          over ? 'border-fg bg-selected' : 'border-border-strong bg-subtle/40')}
      >
        <Upload aria-hidden className="h-5 w-5 text-muted" strokeWidth={1.5} />
        <p className="text-base text-fg">{t('documents.upload.drop')}</p>
        <p className="text-sm text-muted">{t('documents.upload.limit', { mb: Math.floor(maxBytes / 1_000_000) })}</p>
        <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
          <input id={inputId} ref={input} type="file" multiple className="sr-only" data-testid="file-input"
            onChange={(e) => { if (e.target.files?.length) start(e.target.files); e.target.value = '' }} />
          <Button size="sm" onClick={() => input.current?.click()}>{t('documents.upload.choose')}</Button>
          {visibilityChoices && (
            <Select aria-label={t('documents.upload.visibility')} value={visibility} onChange={(e) => setVisibility(e.target.value)} className="w-44" data-testid="upload-visibility">
              {visibilityChoices.map((v) => <option key={v} value={v}>{t(`documents.visibility.${v}`)}</option>)}
            </Select>
          )}
        </div>
      </div>
      {jobs.length > 0 && (
        <ul className="divide-y divide-border rounded-md border border-border" aria-live="polite">
          {jobs.map((j) => (
            <li key={j.id} className="flex items-center gap-3 px-3 py-2" data-testid="upload-job" data-state={j.state}>
              {j.state === 'done' ? <CircleCheck aria-hidden className="h-4 w-4 shrink-0 text-success" strokeWidth={1.5} />
                : j.state === 'failed' ? <CircleAlert aria-hidden className="h-4 w-4 shrink-0 text-danger" strokeWidth={1.5} />
                  : <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />}
              <div className="min-w-0 flex-1">
                <p className="flex justify-between gap-2 text-sm"><span className="truncate text-fg">{j.name}</span><span className="shrink-0 text-muted tabular-nums">{fileSize(j.size)}</span></p>
                {j.state === 'uploading' && <Progress value={Math.round(j.progress * 100)} total={100} className="mt-1" />}
                {j.state === 'failed' && <p className="text-sm text-danger" role="alert">{j.error}</p>}
                {j.state === 'done' && <p className="text-xs text-muted">{t('documents.upload.done')}</p>}
              </div>
              {j.state === 'uploading'
                ? <IconButton size="sm" aria-label={t('documents.upload.cancel', { name: j.name })} onClick={() => j.abort?.()}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
                : <IconButton size="sm" aria-label={t('common.dismiss')} onClick={() => setJobs((xs) => xs.filter((x) => x.id !== j.id))}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- preview */

export function PreviewDialog({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['document', id], queryFn: () => api.document(id!), enabled: !!id })
  const d: DocumentPreview | undefined = q.data
  return (
    <Dialog open={!!id} onClose={onClose} title={d?.filename ?? t('documents.preview.title')} size="lg"
      description={d ? `${d.kind.toUpperCase()} · ${fileSize(d.size)} · ${t('documents.passages', { count: d.chunks })}` : undefined}
      footer={d && <ButtonAnchor href={api.documentDownloadUrl(d.id)} download><Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('documents.download')}</ButtonAnchor>}>
      {q.isPending && <Loading />}
      <ErrorNote error={q.error} onRetry={() => q.refetch()} />
      {d && (d.preview
        ? <pre className="max-h-[55vh] overflow-auto rounded-md border border-border bg-subtle/50 p-3 font-sans text-sm leading-6 whitespace-pre-wrap text-fg" data-testid="doc-preview">{d.preview}</pre>
        : <p className="text-muted">{t('documents.preview.none')}</p>)}
    </Dialog>
  )
}

/* ---------------------------------------------------------------- list */

/** Documents as a table: name, kind, size, owner, visibility, passages and status; preview, download, delete. */
export function DocumentsTable({ rows, loading, error, onRetry, me, isAdmin, empty, queryKey }: {
  rows: LibraryDocument[] | undefined; loading?: boolean; error?: unknown; onRetry?: () => void; me: string; isAdmin: boolean
  empty?: ReactNode; queryKey: unknown[]
}) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [preview, setPreview] = useState<string | null>(null)
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteDocument(id),
    onSuccess: () => toast(t('documents.deleted'), 'success'),
    onError: (e) => toast((e as Error).message, 'danger'),
    onSettled: () => qc.invalidateQueries({ queryKey }),
  })
  const cols: Column<LibraryDocument>[] = [
    {
      id: 'name', header: t('documents.col.file'), sort: (d) => d.filename.toLowerCase(),
      cell: (d) => (
        <button type="button" onClick={() => setPreview(d.id)} className="flex min-w-0 items-center gap-2.5 text-left" data-testid="doc-name">
          <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
          <span className="min-w-0">
            <span className="block truncate font-medium text-fg hover:underline">{d.filename}</span>
            <span className="block truncate text-xs text-muted"><span className="uppercase">{d.kind}</span>{d.source && d.source !== 'upload' ? ` · ${t(`documents.source.${d.source}`, { defaultValue: d.source })}` : ''}</span>
          </span>
        </button>
      ),
    },
    { id: 'owner', header: t('documents.col.owner'), width: '9rem', hideBelow: 'md', sort: (d) => d.owner_name ?? '', cell: (d) => <span className="text-sm text-fg">{d.owner_name ?? '—'}</span> },
    { id: 'vis', header: t('documents.col.visibility'), width: '9rem', hideBelow: 'sm', cell: (d) => <VisibilityChip v={d.visibility} /> },
    {
      id: 'status', header: t('documents.col.status'), width: '10rem', hideBelow: 'lg',
      cell: (d) => <span className="flex items-center gap-2"><Badge tone={d.status === 'ready' ? 'success' : d.status === 'failed' ? 'danger' : 'info'}>{t(`documents.status.${d.status}`, { defaultValue: d.status })}</Badge><span className="text-xs text-muted tabular-nums">{num(d.chunks)}</span></span>,
    },
    { id: 'size', header: t('documents.col.size'), width: '6rem', align: 'right', hideBelow: 'sm', sort: (d) => d.size, cell: (d) => <span className="text-sm text-muted">{fileSize(d.size)}</span> },
    { id: 'added', header: t('documents.col.added'), width: '7rem', align: 'right', sort: (d) => d.created_at, hideBelow: 'md', cell: (d) => <RelTime iso={d.created_at} className="text-sm text-muted" /> },
    {
      id: 'act', header: <span className="sr-only">{t('common.actions')}</span>, width: '7.5rem', align: 'right',
      cell: (d) => (
        <span className="flex justify-end gap-0.5">
          <IconButton size="sm" aria-label={t('documents.previewNamed', { name: d.filename })} onClick={() => setPreview(d.id)}><Eye aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
          <ButtonAnchor size="sm" variant="ghost" href={api.documentDownloadUrl(d.id)} aria-label={t('documents.downloadNamed', { name: d.filename })} className="w-7 px-0 text-muted"><Download aria-hidden className="h-4 w-4" strokeWidth={1.5} /></ButtonAnchor>
          {(d.owner_id === me || isAdmin) && (
            <ConfirmButton size="sm" variant="ghost" title={t('documents.deleteTitle', { name: d.filename })} body={t('documents.deleteBody')} confirmLabel={t('documents.delete')}
              onConfirm={() => remove.mutate(d.id)} data-testid="doc-delete">
              <Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} /><span className="sr-only">{t('documents.deleteNamed', { name: d.filename })}</span>
            </ConfirmButton>
          )}
        </span>
      ),
    },
  ]
  return (
    <>
      <DataTable caption={t('documents.caption')} columns={cols} rows={rows} rowKey={(d) => d.id} loading={loading} error={error} onRetry={onRetry}
        initialSort={{ id: 'added', dir: 'desc' }} rowTestId="doc-row"
        empty={empty ?? <EmptyState compact icon={FileText} title={t('documents.emptyTitle')}>{t('documents.emptyBody')}</EmptyState>} />
      <PreviewDialog id={preview} onClose={() => setPreview(null)} />
    </>
  )
}

/* ---------------------------------------------------------------- search */

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** The excerpt with every query term marked. */
export function Highlight({ text, query }: { text: string; query: string }) {
  const terms = query.toLowerCase().split(/\W+/).filter((w) => w.length > 1)
  if (!terms.length) return <>{text}</>
  const re = new RegExp(`(${terms.map(escapeRe).join('|')})`, 'gi')
  return <>{text.split(re).map((part, i) => (i % 2 === 1
    ? <mark key={i} className="rounded-sm bg-warning-subtle px-0.5 text-fg">{part}</mark>
    : <Fragment key={i}>{part}</Fragment>))}</>
}

/** Full-text search over the documents this person may read (an Extensyv's and the library), with excerpts. */
export function DocSearch({ extensyvId }: { extensyvId?: string }) {
  const { t } = useTranslation()
  const [q, setQ] = useState('')
  const [asked, setAsked] = useState('')
  const [preview, setPreview] = useState<string | null>(null)
  const res = useQuery({ queryKey: ['doc-search', extensyvId ?? 'all', asked], queryFn: () => api.searchDocuments(asked, extensyvId), enabled: !!asked })
  return (
    <div data-testid="doc-search">
      <form role="search" className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setAsked(q.trim()) }}>
        <label htmlFor="doc-q" className="sr-only">{t('documents.search.label')}</label>
        <div className="relative flex-1">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-muted" strokeWidth={1.5} />
          <Input id="doc-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('documents.search.placeholder')} className="pl-8" maxLength={500} />
        </div>
        <Button type="submit" disabled={!q.trim()} loading={res.isFetching}>{t('documents.search.button')}</Button>
      </form>
      {asked && res.data && (
        res.data.results.length === 0
          ? <p className="mt-3 text-sm text-muted">{t('documents.search.none', { q: asked })}</p>
          : (
            <ol className="mt-3 divide-y divide-border rounded-md border border-border" data-testid="search-results">
              {res.data.results.map((r) => (
                <li key={`${r.document_id}-${r.chunk}`} className="px-3 py-2.5">
                  <button type="button" onClick={() => setPreview(r.document_id)} className="flex items-center gap-2 text-sm font-medium text-fg hover:underline">
                    <FileText aria-hidden className="h-3.5 w-3.5 text-muted" strokeWidth={1.5} />{r.filename}
                    <span className="font-normal text-muted tabular-nums">· {t('documents.search.passage', { n: r.chunk + 1 })}</span>
                  </button>
                  <p className="mt-1 text-sm leading-6 text-muted"><Highlight text={r.excerpt} query={asked} /></p>
                </li>
              ))}
            </ol>
          )
      )}
      <div className="mt-2 empty:hidden"><ErrorNote error={res.error} /></div>
      <PreviewDialog id={preview} onClose={() => setPreview(null)} />
    </div>
  )
}

/* ---------------------------------------------------------------- import from Drive / SharePoint */

/** Connected personal file providers (Google Drive, Microsoft OneDrive / SharePoint); empty when none. */
export function useFileProviders(): ('google' | 'microsoft')[] {
  const q = useQuery({ queryKey: ['my-integrations'], queryFn: api.myIntegrations, staleTime: 60_000, ...optional })
  if (isMissing(q.error)) return []
  return (q.data ?? []).filter((c) => c.connected && c.kinds.includes('files')).map((c) => c.provider as 'google' | 'microsoft')
}

export function DriveImport({ extensyvId, providers }: { extensyvId: string; providers: ('google' | 'microsoft')[] }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [provider, setProvider] = useState(providers[0])
  const [q, setQ] = useState('')
  const [asked, setAsked] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  const files = useQuery({ queryKey: ['drive-files', provider, asked], queryFn: () => api.driveFiles(provider, asked || undefined), enabled: open })
  const imp = useMutation({
    mutationFn: () => api.importFiles({ provider, file_ids: picked, extensyv_id: extensyvId, visibility: 'extensyv' }),
    onSuccess: () => { setPicked([]); qc.invalidateQueries({ queryKey: ['extensyv-documents', extensyvId] }) },
  })
  if (!providers.length) return null
  const label = (p: string) => t(`documents.import.${p}`)
  return (
    <>
      <Button onClick={() => setOpen(true)} data-testid="drive-import"><CloudDownload aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('documents.import.button')}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('documents.import.title')} size="lg"
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>{t('common.close')}</Button>
          <Button variant="primary" disabled={!picked.length} loading={imp.isPending} onClick={() => imp.mutate()}>{t('documents.import.importN', { count: picked.length })}</Button>
        </>}>
        <div className="space-y-3">
          <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); setAsked(q.trim()) }}>
            {providers.length > 1 && (
              <Select aria-label={t('documents.import.source')} value={provider} onChange={(e) => { setProvider(e.target.value as 'google' | 'microsoft'); setPicked([]) }} className="w-48">
                {providers.map((p) => <option key={p} value={p}>{label(p)}</option>)}
              </Select>
            )}
            <Input aria-label={t('documents.import.search')} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('documents.import.search')} className="min-w-40 flex-1" />
            <Button type="submit">{t('documents.search.button')}</Button>
          </form>
          {files.isPending && <Loading />}
          <ErrorNote error={files.error} onRetry={() => files.refetch()} />
          {files.data && (
            <ul className="max-h-[45vh] divide-y divide-border overflow-y-auto rounded-md border border-border">
              {files.data.length === 0 && <li className="px-3 py-3 text-sm text-muted">{t('documents.import.none')}</li>}
              {files.data.map((f: DriveFile) => (
                <li key={f.file_id}>
                  <label className={cn('flex items-center gap-3 px-3 py-2 text-sm', f.folder ? 'text-muted' : 'cursor-pointer hover:bg-hover')}>
                    <input type="checkbox" className="h-4 w-4 accent-accent" disabled={f.folder} checked={picked.includes(f.file_id)}
                      onChange={(e) => setPicked(e.target.checked ? [...picked, f.file_id] : picked.filter((x) => x !== f.file_id))} />
                    {f.folder ? <Folder aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /> : <FileText aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />}
                    <span className="min-w-0 flex-1 truncate text-fg">{f.name}</span>
                    <span className="shrink-0 text-xs text-muted tabular-nums">{fileSize(f.size)}</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          {imp.data && (
            <ul className="space-y-1 text-sm" aria-live="polite">
              {imp.data.results.map((r: ImportResult) => (
                <li key={r.file_id} className="flex items-center gap-2">
                  {r.status === 'imported' ? <CircleCheck aria-hidden className="h-4 w-4 text-success" strokeWidth={1.5} /> : <CircleAlert aria-hidden className="h-4 w-4 text-danger" strokeWidth={1.5} />}
                  <span className="text-fg">{r.name ?? r.file_id}</span>{r.error && <span className="text-muted">· {r.error}</span>}
                </li>
              ))}
            </ul>
          )}
          <ErrorNote error={imp.error} />
        </div>
      </Dialog>
    </>
  )
}
