import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowRight, FileSignature, KeyRound, Lock, ScrollText } from 'lucide-react'
import { api, browser, safeReturnTo } from '../api/client'
import Card from '../components/Card'
import { Avatar, Button, ErrorNote, Field, Input, SkeletonList, Wordmark } from '../components/ui'
import type { CardView } from '../types'

/** A real card, rendered by the same component the decider uses, with sample content. */
const PREVIEW: CardView = {
  id: 'preview', decision_id: 'preview', meenoe_id: 'preview', meenoe_title: 'Q4 Vendor Consolidation', decision_title: 'Acme renewal',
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

const FACTS = [
  { icon: Lock, text: 'Each participant writes a private mandate for their own advocate agent.' },
  { icon: FileSignature, text: 'The agents deliberate in rounds; the decider gets one card with the strongest objection.' },
  { icon: ScrollText, text: 'Every step lands in a hash-chained ledger you can verify and export.' },
]

export default function Login() {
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
  useEffect(() => { document.title = 'Sign in · Meenoe' }, [])
  return (
    <div className="grid min-h-full lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <main className="flex min-h-full flex-col px-5 py-8 sm:px-10 lg:px-14">
        <Wordmark size="md" />
        <div className="my-auto w-full max-w-[400px] py-10">
          <h1 className="text-xl font-semibold text-fg">Sign in to Meenoe</h1>
          <ul className="mt-4 space-y-2.5">
            {FACTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex gap-2.5 text-base text-muted">
                <Icon aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-faint" strokeWidth={1.5} />{text}
              </li>
            ))}
          </ul>
          <div className="mt-8 space-y-6">
            {error && <ErrorNote error={{ message: error }} />}
            {config.isPending && <SkeletonList rows={2} />}
            <ErrorNote error={config.error} onRetry={() => config.refetch()} />
            {config.data?.sso && (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); browser.go(api.ssoLoginUrl(returnTo, email)) }}>
                <Field label="Work email" hint="Optional. Helps your identity provider pick the right account.">
                  <Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
                </Field>
                <Button type="submit" variant="primary" size="lg" className="w-full" data-testid="sso-login">
                  <KeyRound aria-hidden className="h-4 w-4" strokeWidth={1.5} />Sign in with SSO
                </Button>
              </form>
            )}
            {config.data && !config.data.sso && !config.data.dev_login && (
              <p className="rounded-md border border-border bg-subtle px-3 py-2.5 text-base text-muted">Sign-in is not configured on this server. Ask your administrator.</p>
            )}
            {config.data?.dev_login && (
              <section aria-labelledby="dev-signin">
                <div className="flex items-baseline justify-between gap-3">
                  <h2 id="dev-signin" className="text-sm font-medium text-fg">Development sign-in</h2>
                  <span className="text-xs text-muted">local servers only</span>
                </div>
                {devUsers.isPending && <SkeletonList rows={3} />}
                {devUsers.data?.length === 0 && (
                  <p className="mt-2 text-sm text-muted">No people yet. Run <code className="rounded-sm bg-subtle px-1 font-mono text-xs">python -m app.cli seed-demo</code>.</p>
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
        <p className="text-xs text-faint">Meenoe replaces the meeting with its record.</p>
      </main>
      <aside aria-label="What a decision card looks like" className="hidden border-l border-border bg-sidebar lg:flex lg:items-center lg:justify-center lg:p-12">
        <div className="w-full max-w-[640px]">
          <p className="mb-3 text-sm text-muted">What a decider receives instead of a meeting</p>
          <div inert aria-hidden className="select-none">
            <Card card={PREVIEW} onRespond={() => {}} shortcuts to="Alice Chen, VP Operations" />
          </div>
        </div>
      </aside>
    </div>
  )
}
