import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowRight, KeyRound } from 'lucide-react'
import { api, browser, safeReturnTo } from '../api/client'
import { Avatar, Button, ErrorNote, Eyebrow, Field, Input, Loading, Wordmark } from '../components/ui'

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
    // A full page load so nothing cached for a previous person survives.
    onSuccess: () => browser.go(returnTo),
  })
  return (
    <div className="min-h-full px-4 py-12 sm:px-6 sm:py-16">
      <main className="mx-auto w-full max-w-md">
        <Wordmark size="lg" />
        <h1 className="mt-8 font-serif text-title font-medium text-ink">Sign in</h1>
        <p className="mt-2 text-lead text-muted">
          Meenoe replaces the meeting. Write a private mandate, let your agent argue it, decide on one page.
        </p>
        <div className="mt-8 space-y-8">
          {error && <ErrorNote error={{ message: error }} />}
          {config.isPending && <Loading />}
          <ErrorNote error={config.error} />
          {config.data?.sso && (
            <form
              className="space-y-4 border-t border-ink pt-6"
              onSubmit={(e) => { e.preventDefault(); browser.go(api.ssoLoginUrl(returnTo, email)) }}
            >
              <Field label="Work email" hint="Optional. Helps your identity provider pick the right account.">
                <Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
              </Field>
              <Button type="submit" variant="primary" size="lg" className="w-full" data-testid="sso-login">
                <KeyRound aria-hidden className="h-4 w-4" strokeWidth={1.75} />Sign in with SSO
              </Button>
            </form>
          )}
          {config.data && !config.data.sso && !config.data.dev_login && (
            <p className="text-body text-muted">Sign-in is not configured on this server. Ask your administrator.</p>
          )}
          {config.data?.dev_login && (
            <section className="border-t border-rule pt-6" aria-labelledby="dev-signin">
              <h2 id="dev-signin" className="text-heading font-semibold text-ink">Development sign-in</h2>
              <p className="mt-1 text-caption text-muted">Enabled on this server for local development only. Pick a person.</p>
              {devUsers.isPending && <Loading />}
              {devUsers.data?.length === 0 && (
                <p className="mt-4 text-body text-muted">No people yet. Run <code className="rounded-sm bg-sunken px-1 text-micro">python -m app.cli seed-demo</code>.</p>
              )}
              {devUsers.data && devUsers.data.length > 0 && (
                <ul className="mt-4 divide-y divide-rule border-y border-rule">
                  {devUsers.data.map((u) => (
                    <li key={u.email}>
                      <button
                        type="button"
                        data-testid={`dev-login-${u.email}`}
                        disabled={devLogin.isPending}
                        onClick={() => devLogin.mutate(u.email)}
                        className="group flex min-h-12 w-full items-center gap-4 py-2 text-left transition-colors hover:bg-sunken disabled:opacity-60"
                      >
                        <Avatar name={u.name} />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-body font-medium text-ink">{u.name}</span>
                          <span className="block truncate text-caption text-muted">
                            {u.email}{u.title && ` · ${u.title}`}{u.orgs.length > 0 && ` · ${u.orgs.join(', ')}`}
                          </span>
                        </span>
                        <ArrowRight aria-hidden className="mr-2 h-4 w-4 shrink-0 text-muted group-hover:text-accent" strokeWidth={1.75} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="mt-4"><ErrorNote error={devLogin.error ?? devUsers.error} /></div>
            </section>
          )}
        </div>
        <Eyebrow className="mt-16">Private mandates · advocate agents · one decision card · a verifiable record</Eyebrow>
      </main>
    </div>
  )
}