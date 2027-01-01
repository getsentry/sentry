import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {DOMAIN_VIEW_BASE_URL} from 'sentry/views/insights/pages/domainViewBaseUrl';
import {
  DomainViewHeader,
  type Props as HeaderProps,
} from 'sentry/views/insights/pages/domainViewHeader';

import {FRONTEND_LANDING_SUB_PATH, FRONTEND_LANDING_TITLE, MODULES} from './settings';

type Props<T extends string = string> = {
  breadcrumbs?: HeaderProps['additionalBreadCrumbs'];
  headerActions?: HeaderProps['additonalHeaderActions'];
  headerTitle?: HeaderProps['headerTitle'];
  hideDefaultTabs?: HeaderProps['hideDefaultTabs'];
  module?: HeaderProps['selectedModule'];
  tabs?: HeaderProps<T>['tabs'];
};

// TODO - add props to append to breadcrumbs and change title
export function FrontendHeader<T extends string = string>({
  module,
  headerActions,
  headerTitle,
  breadcrumbs,
  tabs,
  hideDefaultTabs,
}: Props<T>) {
  const {slug} = useOrganization();

  const frontendBaseUrl = normalizeUrl(
    `/organizations/${slug}/${DOMAIN_VIEW_BASE_URL}/${FRONTEND_LANDING_SUB_PATH}/`
  );

  return (
    <DomainViewHeader
      domainBaseUrl={frontendBaseUrl}
      domainTitle={FRONTEND_LANDING_TITLE}
      modules={MODULES}
      selectedModule={module}
      additionalBreadCrumbs={breadcrumbs}
      additonalHeaderActions={headerActions}
      headerTitle={headerTitle}
      tabs={tabs}
      hideDefaultTabs={hideDefaultTabs}
    />
  );
}
