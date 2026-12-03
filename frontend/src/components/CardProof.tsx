import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MessageCircle, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api } from '../api/client'
import type { ChainCheck } from '../types'
import { Button, Textarea } from './ui'

const MAX_REASON = 500

/** What was checked for this card. Every line is a guarantee the code enforces for every card; the button runs the check on
 *  the record and prints what the server answers, a failure included. It calls the API directly so any screen that shows a
 *  card can show this without a query provider. */
export function Assurance({ extensyvId }: { extensyvId: string }) {
  const { t } = useTranslation()
  const [state, setState] = useState<{ busy: boolean; result?: ChainCheck; error?: Error }>({ busy: false })
  const run = () => {
    setState({ busy: true })
    api.verifyLedger(extensyvId).then((result) => setState({ busy: false, result }), (error: Error) => setState({ busy: false, error }))
  }
  const { result, error } = state
  return (
    <details className="group border-t border-border px-5 py-3 text-sm @xl:px-6" data-testid="card-assurance">
      <summary className="flex cursor-pointer items-center gap-2 text-muted marker:content-none hover:text-fg">
        <ShieldCheck aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.5} />{t('card.assurance.title')}
      </summary>
      <ul className="mt-2 list-disc space-y-1 pl-9 text-muted">
        {(['limits', 'locked', 'objection', 'person', 'record'] as const).map((k) => <li key={k}>{t(`card.assurance.${k}`)}</li>)}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 pl-6">
        <Button size="sm" onClick={run} loading={state.busy} data-testid="assurance-verify">{t('card.assurance.verify')}</Button>
        <span role="status" aria-live="polite" data-testid="assurance-result" className="text-sm">
          {result?.ok && (
            <span className="inline-flex items-center gap-1.5 text-fg">
              <ShieldCheck aria-hidden className="h-4 w-4 text-success" strokeWidth={1.5} />{t('ledger.verified')} · {t('ledger.entries', { count: result.events })}
            </span>
          )}
          {result && !result.ok && (
            <span className="inline-flex items-start gap-1.5 text-fg">
              <ShieldAlert aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-danger" strokeWidth={1.5} />
              <span>{t('ledger.broken')} · {result.reason && result.reason !== 'edited' ? t(`ledger.reason.${result.reason}`) : t('ledger.brokenAt', { seq: result.broken_at })}</span>
            </span>
          )}
          {error && <span className="text-danger">{error.message}</span>}
        </span>
      </div>
    </details>
  )
}

/** "I would rather talk." A recorded request with a reason, so that wanting a conversation is something Extensyv knows about
 *  and not a meeting arranged on the side. */
export function LiveRequest({ extensyvId, decisionId, disabled }: { extensyvId: string; decisionId: string; disabled?: boolean }) {
  const { t } = useTranslation()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [state, setState] = useState<{ busy: boolean; sent?: boolean; error?: Error }>({ busy: false })
  const send = () => {
    setState({ busy: true })
    api.requestLive(extensyvId, decisionId, reason.trim()).then(
      () => { setState({ busy: false, sent: true }); setOpen(false); setReason('') },
      (error: Error) => setState({ busy: false, error }),
    )
  }
  if (state.sent) return <p role="status" data-testid="live-sent" className="mt-3 text-sm text-muted">{t('card.live.sent')}</p>
  return (
    <div className="mt-3" data-testid="card-live">
      {!open ? (
        <Button variant="ghost" size="sm" disabled={disabled} onClick={() => setOpen(true)} data-testid="live-open">
          <MessageCircle aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('card.live.ask')}
        </Button>
      ) : (
        <div className="max-w-[60ch] space-y-2">
          <label htmlFor={id} className="block text-sm font-medium text-fg">{t('card.live.prompt')}</label>
          <Textarea id={id} autoFocus rows={2} value={reason} maxLength={MAX_REASON} onChange={(e) => setReason(e.target.value)} data-testid="live-reason" placeholder={t('card.live.placeholder')} />
          <p className="text-xs text-muted">{t('card.live.hint')}</p>
          {state.error && <p role="alert" className="text-sm text-danger">{state.error.message}</p>}
          <div className="flex gap-2">
            <Button size="sm" variant="primary" disabled={!reason.trim()} loading={state.busy} onClick={send} data-testid="live-send">{t('card.live.send')}</Button>
            <Button size="sm" variant="ghost" onClick={() => { setOpen(false); setReason('') }}>{t('common.cancel')}</Button>
          </div>
        </div>
      )}
    </div>
  )
}
