import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { api, browser, safeReturnTo } from '../api/client'
import { Avatar, Button, ErrorNote, Field, Input } from '../components/ui'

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
    <div className="flex min-h-full items-start justify-center px-4 py-16">
      <div className="w-full max-w-md space-y-6">
        <div className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-base text-white">M</span>
          Sign in to Meenoe
        </div>
        {error && <ErrorNote error={{ message: error }} />}
        {config.isPending && <p className="text-sm text-slate-500">Loading…</p>}
        <ErrorNote error={config.error} />

        {config.data?.sso && (
          <form
            className="space-y-3 rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200"
            onSubmit={(e) => { e.preventDefault(); browser.go(api.ssoLoginUrl(returnTo, email)) }}
          >
            <Field label="Work email" hint="Optional. Helps your identity provider pick the right account.">
              <Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
            </Field>
            <Button type="submit" variant="primary" className="w-full" data-testid="sso-login">Sign in with SSO</Button>
          </form>
        )}

        {config.data && !config.data.sso && !config.data.dev_login && (
          <p className="text-sm text-slate-500">Sign-in is not configured on this server. Ask your administrator.</p>
        )}

        {config.data?.dev_login && (
          <section className="space-y-2 rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200" aria-label="Development sign-in">
            <h2 className="text-sm font-semibold text-slate-800">Development sign-in</h2>
            <p className="text-xs text-slate-500">Enabled on this server for local development only.</p>
            {devUsers.data?.length === 0 && <p className="text-sm text-slate-500">No people yet. Run <code className="rounded bg-slate-100 px-1">python -m app.cli seed-demo</code>.</p>}
            <ul className="space-y-1">
              {devUsers.data?.map((u) => (
                <li key={u.email}>
                  <button
                    data-testid={`dev-login-${u.email}`}
                    disabled={devLogin.isPending}
                    onClick={() => devLogin.mutate(u.email)}
                    className="flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-slate-50 disabled:opacity-60"
                  >
                    <Avatar name={u.name} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-slate-900">{u.name}</span>
                      <span className="block truncate text-xs text-slate-500">
                        {u.email}{u.title && ` · ${u.title}`}{u.orgs.length > 0 && ` · ${u.orgs.join(', ')}`}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <ErrorNote error={devLogin.error ?? devUsers.error} />
          </section>
        )}
      </div>
    </div>
  )
}
