import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import { ErrorNote, Loading, Section } from '../../components/ui'
import { AI_KEY, Assignments } from '../../components/ai/Assignments'
import { Catalog } from '../../components/ai/Catalog'
import { Providers } from '../../components/ai/Providers'

/** Models and voice. Providers are added, their models are found by asking them and chosen from the list, and each kind of call, each
 * member's agent and voice mode use models from that list. */
export default function Ai() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: AI_KEY, queryFn: api.aiSettings })
  return (
    <div className="space-y-10">
      <Section layout="settings" title={t('ai.providers.title')} description={t('ai.providers.lead')}>
        <Providers />
      </Section>
      <Section layout="settings" title={t('ai.catalog.title')} description={t('ai.catalog.lead')}>
        <Catalog />
      </Section>
      <Section layout="settings" title={t('ai.assign.title')} description={t('ai.assign.lead')}>
        {q.error ? <ErrorNote error={q.error} /> : !q.data ? <Loading /> : <Assignments key={q.data.updated_at ?? 'new'} ai={q.data} />}
      </Section>
    </div>
  )
}
