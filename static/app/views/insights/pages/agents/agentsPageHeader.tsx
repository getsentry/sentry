import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {DOMAIN_VIEW_BASE_URL} from 'sentry/views/insights/pages/domainViewBaseUrl';
import {
  DomainViewHeader,
  type Props as HeaderProps,
} from 'sentry/views/insights/pages/domainViewHeader';

import {AGENTS_LANDING_SUB_PATH, AGENTS_SIDEBAR_LABEL, MODULES} from './settings';

type Props = {module?: HeaderProps['selectedModule']};

export function AgentsPageHeader({module}: Props) {
  const organization = useOrganization();

  const agentsBaseUrl = normalizeUrl(
    `/organizations/${organization.slug}/${DOMAIN_VIEW_BASE_URL}/${AGENTS_LANDING_SUB_PATH}/`
  );

  return (
    <DomainViewHeader
      domainBaseUrl={agentsBaseUrl}
      domainTitle={AGENTS_SIDEBAR_LABEL}
      modules={MODULES}
      selectedModule={module}
    />
  );
}
