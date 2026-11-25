import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Download, FileText } from 'lucide-react'
import { ApiError } from '../../api/client'
import { ButtonAnchor, Dialog, ErrorState, Loading } from '../ui'

async function fetchHtml(url: string): Promise<string> {
  const res = await fetch(url, { credentials: 'same-origin' })
  if (!res.ok) {
    let detail = res.statusText
    try { const j = await res.json(); detail = typeof j.detail === 'string' ? j.detail : detail } catch { /* not json */ }
    throw new ApiError(res.status, detail)
  }
  return res.text()
}

/** Minutes or a resolution as HTML, previewed in a fully sandboxed frame (no scripts, no same-origin access),
 * with the PDF one click away. */
export default function ExportPreview({ open, onClose, title, htmlUrl, pdfUrl }: {
  open: boolean; onClose: () => void; title: string; htmlUrl: string; pdfUrl: string
}) {
  const { t } = useTranslation()
  const html = useQuery({ queryKey: ['export-html', htmlUrl], queryFn: () => fetchHtml(htmlUrl), enabled: open, staleTime: 0, gcTime: 0 })
  return (
    <Dialog
      open={open} onClose={onClose} title={title} size="lg"
      footer={<ButtonAnchor href={pdfUrl} target="_blank" rel="noopener" variant="primary" data-testid="export-pdf"><Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('governance.export.pdf')}</ButtonAnchor>}
    >
      {html.isPending && <Loading>{t('governance.export.loading')}</Loading>}
      {html.error && <ErrorState error={html.error} onRetry={() => html.refetch()} title={t('governance.export.failed')} />}
      {html.data != null && (
        <iframe
          title={title} sandbox="" srcDoc={html.data} data-testid="export-frame"
          className="h-[60vh] w-full rounded-md border border-border bg-white"
        />
      )}
      {!html.isPending && !html.error && html.data === '' && <p className="flex items-center gap-2 text-muted"><FileText aria-hidden className="h-4 w-4" />{t('common.empty')}</p>}
    </Dialog>
  )
}
