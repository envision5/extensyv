import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import { ButtonLink, EmptyState, Panel } from '../components/ui'

/** Any address the router does not know. It sits inside the app shell, so the sidebar is still there. */
export default function NotFound() {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  return (
    <Panel>
      <EmptyState
        ghost title={t('common.notFound.title')}
        action={<>
          <ButtonLink to="/" variant="primary" size="sm">{t('common.notFound.home')}</ButtonLink>
          <ButtonLink to="/extensyvs" size="sm">{t('common.notFound.extensyvs')}</ButtonLink>
        </>}
      >
        <span data-testid="not-found">{t('common.notFound.body', { path: pathname })}</span>
      </EmptyState>
    </Panel>
  )
}
