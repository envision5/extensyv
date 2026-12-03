import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowRight, FileSignature, KeyRound, Lock, MailWarning, ScrollText } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { api, browser, safeReturnTo } from '../api/client'
import Card from '../components/Card'
import { Avatar, Button, ErrorNote, Field, Input, SkeletonList, Wordmark } from '../components/ui'
import type { CardView } from '../types'

/** A real card, rendered by the same component the decider uses, with sample content. */
const PREVIEW: CardView = {
  id: 'preview', decision_id: 'preview', extensyv_id: 'preview', extensyv_title: 'Q4 Vendor Consolidation', decision_title: 'Acme renewal',
  user_id: 'alice', card_type: 'recommendation', status: 'pending', iteration: 2, shown_at: new Date().toISOString(), viewed_at: null,
  response: null, response_option_id: null, response_at: null, user_note: null, decision_status: 'converging',
  blockers: { 'acme-12': [] },
  payload: {
    decision_id: 'preview', title: 'Acme renewal', card_type: 'recommendation',
    summary: 'Renew Acme for 12 months with an exit clause, at $246k a year.',
    recommendation: 'Renew Acme — 12 months @ $246k/yr', recommended_option_id: 'acme-12', confidence: 0.84,
    strongest_objection: 'Beta Corp is 19% dearer but leaves you free in Q3, when the reorganisation may change what you need. The 12-month term limits, but does not remove, that lock-in.',
    stakes: 'high', reversible: false, deadline: new Date(Date.now() + 2 * 86_400_000).toISOString(),
    options: [{ id: 'approve', label: 'Approve Acme, 12 months', option_id: 'acme-12' }, { id: 'object', label: 'Object' }, { id: 'takeover', label: 'Take over' }],
    options_shown: [
      { id: 'acme-12', label: 'Renew Acme — 12 months, exit clause', amount: 246000, term_months: 12, amended: true },
      { id: 'acme-18', label: 'Renew Acme — 18 months', amount: 240000, term_months: 18 },
      { id: 'beta-12', label: 'Switch to Beta Corp — 12 months', amount: 292800, term_months: 12 },
    ],
    factions: [], escalations: [], convergence: { score: 0.84, reason: 'Three of three agents back the amended Acme option.', converged: true }, iteration: 2,
  },
}

const FACTS = [{ icon: Lock, key: 'mandate' }, { icon: FileSignature, key: 'rounds' }, { icon: ScrollText, key: 'ledger' }]

/** A guest's sign-in link failed (/auth/magic redirects here with ?error=): say why and send a fresh one. */
function LinkProblem({ message }: { message: string }) {
  const { t } = useTranslation()
  const [email, setEmail] = useState('')
  const send = useMutation({ mutationFn: () => api.requestMagicLink(email.trim()) })
  return (
    <div className="rounded-lg border border-warning/40 bg-warning-subtle px-4 py-3" data-testid="link-problem">
      <p role="alert" className="flex items-start gap-2 text-base text-fg">
        <MailWarning aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-warning" strokeWidth={1.5} />
        <span><span className="font-medium">{t('login.linkProblem')}</span> {message}</span>
      </p>
      {send.isSuccess ? (
        <p role="status" className="mt-3 text-sm text-fg" data-testid="magic-sent">{t('login.magicSent', { email: email.trim() })}</p>
      ) : (
        <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (email.trim()) send.mutate() }}>
          <label htmlFor="magic-email" className="sr-only">{t('login.guestEmail')}</label>
          <Input id="magic-email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t('login.guestEmail')} className="min-w-48 flex-1" data-testid="magic-email" />
          <Button type="submit" variant="primary" disabled={!email.trim()} loading={send.isPending} data-testid="magic-request">{t('login.magicRequest')}</Button>
          <div className="basis-full empty:hidden"><ErrorNote error={send.error} /></div>
        </form>
      )}
    </div>
  )
}

export default function Login() {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const returnTo = safeReturnTo(params.get('return_to'))
  const error = params.get('error')
  const [email, setEmail] = useState('')
  const config = useQuery({ queryKey: ['auth-config'], queryFn: api.authConfig, retry: false })
  const devUsers = useQuery({
    queryKey: ['dev-users'], queryFn: api.devUsers, enabled: !!config.data?.dev_login, retry: false,
  })
  const devLogin = useMutation({
    mutationFn: api.devLogin,
    // a full page load so nothing cached for a previous person survives
    onSuccess: () => browser.go(returnTo),
  })
  useEffect(() => { document.title = `${t('login.title')} · Extensyv` }, [t])
  return (
    <div className="grid min-h-full lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <main className="flex min-h-full flex-col px-5 py-8 sm:px-10 lg:px-14">
        <Wordmark size="md" />
        <div className="my-auto w-full max-w-[400px] py-10">
          <h1 className="text-xl font-semibold text-fg">{t('login.heading')}</h1>
          <ul className="mt-4 space-y-2.5">
            {FACTS.map(({ icon: Icon, key }) => (
              <li key={key} className="flex gap-2.5 text-base text-muted">
                <Icon aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-faint" strokeWidth={1.5} />{t(`login.facts.${key}`)}
              </li>
            ))}
          </ul>
          <div className="mt-8 space-y-6">
            {error && <LinkProblem message={error} />}
            {config.isPending && <SkeletonList rows={2} />}
            <ErrorNote error={config.error} onRetry={() => config.refetch()} />
            {config.data?.sso && (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); browser.go(api.ssoLoginUrl(returnTo, email)) }}>
                <Field label={t('login.workEmail')} hint={t('login.workEmailHint')}>
                  <Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t('login.emailPlaceholder')} />
                </Field>
                <Button type="submit" variant="primary" size="lg" className="w-full" data-testid="sso-login">
                  <KeyRound aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('login.sso')}
                </Button>
              </form>
            )}
            {config.data && !config.data.sso && !config.data.dev_login && (
              <p className="rounded-md border border-border bg-subtle px-3 py-2.5 text-base text-muted">{t('login.notConfigured')}</p>
            )}
            {config.data?.dev_login && (
              <section aria-labelledby="dev-signin">
                <div className="flex items-baseline justify-between gap-3">
                  <h2 id="dev-signin" className="text-sm font-medium text-fg">{t('login.dev')}</h2>
                  <span className="text-xs text-muted">{t('login.devOnly')}</span>
                </div>
                {devUsers.isPending && <SkeletonList rows={3} />}
                {devUsers.data?.length === 0 && (
                  <p className="mt-2 text-sm text-muted">{t('login.noPeople')} <code className="rounded-sm bg-subtle px-1 font-mono text-xs">python -m app.cli seed-demo</code>{t('login.noPeopleEnd')}</p>
                )}
                {devUsers.data && devUsers.data.length > 0 && (
                  <ul className="mt-2 divide-y divide-border overflow-hidden rounded-lg border border-border bg-panel shadow-panel">
                    {devUsers.data.map((u) => (
                      <li key={u.email}>
                        <button
                          type="button" data-testid={`dev-login-${u.email}`} disabled={devLogin.isPending}
                          onClick={() => devLogin.mutate(u.email)}
                          className="group flex min-h-12 w-full items-center gap-3 px-3 py-2 text-left transition-colors hover:bg-hover disabled:opacity-60"
                        >
                          <Avatar name={u.name} size="md" tooltip={false} />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-base font-medium text-fg">{u.name}</span>
                            <span className="block truncate text-sm text-muted">
                              {u.title || u.email}{u.orgs.length > 0 && ` · ${u.orgs.join(', ')}`}
                            </span>
                          </span>
                          <ArrowRight aria-hidden className="h-4 w-4 shrink-0 text-faint group-hover:text-fg" strokeWidth={1.5} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <div className="mt-3 empty:hidden"><ErrorNote error={devLogin.error ?? devUsers.error} /></div>
              </section>
            )}
          </div>
        </div>
        <p className="text-xs text-faint">{t('login.tagline')}</p>
      </main>
      <aside aria-label={t('login.previewAria')} className="hidden border-l border-border bg-sidebar lg:flex lg:items-center lg:justify-center lg:p-12">
        <div className="w-full max-w-[640px]">
          <p className="mb-3 text-sm text-muted">{t('login.preview')}</p>
          <div inert aria-hidden className="select-none">
            <Card card={PREVIEW} onRespond={() => {}} shortcuts to="Alice Chen, VP Operations" />
          </div>
        </div>
      </aside>
    </div>
  )
}
