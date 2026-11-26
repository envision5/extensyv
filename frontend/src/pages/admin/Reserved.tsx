import { useTranslation } from 'react-i18next'
import { Section } from '../../components/ui'
import { OrgReservedList } from '../../components/reserved/ReservedList'
export default function Reserved() {
  const { t } = useTranslation()
  return (
    <Section layout="settings" title={t('reserved.orgTitle')} description={t('reserved.orgLead')}>
      <OrgReservedList />
    </Section>
  )
}
