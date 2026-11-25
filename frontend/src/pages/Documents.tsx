import { useQuery } from '@tanstack/react-query'
import { Download, FileText } from 'lucide-react'
import { api, isMissing, optional } from '../api/client'
import { Badge, ButtonAnchor, DataTable, EmptyState, PageHeader, Panel, RelTime, type Column } from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { num, plural } from '../lib/format'
import type { LibraryDocument } from '../types'

const size = (b: number) => (b >= 1_000_000 ? `${num(b / 1_000_000, { maximumFractionDigits: 1 })} MB` : `${num(Math.max(1, Math.round(b / 1000)))} KB`)

/** The organization's library: files every agent may cite. */
export default function Documents() {
  const docs = useQuery({ queryKey: ['library'], queryFn: api.libraryDocuments, ...optional })
  useBreadcrumbs([{ label: 'Documents' }])
  const cols: Column<LibraryDocument>[] = [
    {
      id: 'name', header: 'File', sort: (d) => d.filename.toLowerCase(),
      cell: (d) => (
        <span className="flex min-w-0 items-center gap-2.5">
          <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
          <span className="min-w-0">
            <span className="block truncate font-medium text-fg">{d.filename}</span>
            <span className="block truncate font-mono text-xs text-faint">{d.sha256.slice(0, 12)}</span>
          </span>
        </span>
      ),
    },
    { id: 'owner', header: 'Added by', hideBelow: 'md', sort: (d) => d.owner_name ?? '', cell: (d) => <span className="text-sm text-fg">{d.owner_name ?? '—'}</span> },
    { id: 'status', header: 'Status', width: '7rem', cell: (d) => <Badge tone={d.status === 'ready' ? 'success' : d.status === 'failed' ? 'danger' : 'info'} className="capitalize">{d.status}</Badge> },
    { id: 'chunks', header: 'Passages', width: '6rem', align: 'right', hideBelow: 'lg', sort: (d) => d.chunks, cell: (d) => <span className="text-sm text-muted">{num(d.chunks)}</span> },
    { id: 'size', header: 'Size', width: '6rem', align: 'right', hideBelow: 'sm', sort: (d) => d.size, cell: (d) => <span className="text-sm text-muted">{size(d.size)}</span> },
    { id: 'added', header: 'Added', width: '7rem', align: 'right', sort: (d) => d.created_at, cell: (d) => <RelTime iso={d.created_at} className="text-sm text-muted" /> },
    {
      id: 'dl', header: <span className="sr-only">Download</span>, width: '3rem', align: 'right',
      cell: (d) => <ButtonAnchor size="sm" variant="ghost" href={api.documentDownloadUrl(d.id)} aria-label={`Download ${d.filename}`} className="w-7 px-0"><Download aria-hidden className="h-4 w-4" strokeWidth={1.5} /></ButtonAnchor>,
    },
  ]
  return (
    <div>
      <PageHeader title="Documents" meta={<span>{docs.data ? `${plural(docs.data.length, 'file')} in the organization library · ` : ''}agents cite these passages as evidence</span>} />
      <Panel>
        {isMissing(docs.error)
          ? <EmptyState icon={FileText} title="The document library is not available on this server yet">Once it is, files added here can be cited by every agent.</EmptyState>
          : (
            <DataTable
              caption="Documents" columns={cols} rows={docs.data} rowKey={(d) => d.id} loading={docs.isPending}
              error={docs.error} onRetry={() => docs.refetch()} initialSort={{ id: 'added', dir: 'desc' }}
              empty={<EmptyState compact icon={FileText} title="No documents yet">Upload price sheets, contracts or policies so agents can cite them.</EmptyState>}
            />
          )}
      </Panel>
    </div>
  )
}
