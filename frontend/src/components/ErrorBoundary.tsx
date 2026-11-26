import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Ghost } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button, ButtonAnchor } from './ui'

/** What the person sees when a screen throws while rendering. Plain anchor and reload, not the router, so it
 *  works even when the crash was in the router or a provider. */
export function CrashScreen({ error }: { error: Error }) {
  const { t } = useTranslation()
  return (
    <main role="alert" className="flex min-h-screen flex-col items-center justify-center bg-bg px-6 text-center text-fg">
      <span className="mb-4 inline-flex h-12 w-12 items-center justify-center rounded-xl border border-border bg-panel text-muted shadow-panel">
        <Ghost aria-hidden className="h-6 w-6 motion-safe:animate-float" strokeWidth={1.5} />
      </span>
      <h1 className="text-xl font-semibold">{t('common.crash.title')}</h1>
      <p className="mt-2 max-w-[52ch] text-base text-muted">{t('common.crash.body')}</p>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        <Button variant="primary" onClick={() => window.location.reload()}>{t('common.crash.reload')}</Button>
        <ButtonAnchor href="/">{t('common.crash.home')}</ButtonAnchor>
      </div>
      <details className="mt-6 max-w-[70ch] text-sm text-faint">
        <summary className="cursor-pointer">{t('common.crash.details')}</summary>
        <pre className="mt-2 whitespace-pre-wrap break-words text-left">{error.message}</pre>
      </details>
    </main>
  )
}

/** Catches render errors anywhere below it and shows the crash screen instead of a blank page. */
export default class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(error: Error, info: ErrorInfo) { console.error(error, info.componentStack) }
  render() { return this.state.error ? <CrashScreen error={this.state.error} /> : this.props.children }
}
