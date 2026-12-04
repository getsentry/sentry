import type {ReactNode} from 'react';

import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import type {DatePageFilterProps} from 'sentry/components/pageFilters/date/datePageFilter';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {useOrganization} from 'sentry/utils/useOrganization';

import {OVERVIEW_PAGE_TITLE} from './settings';
import {useDomainViewFilters} from './useFilters';

interface DomainOverviewPageProvidersProps {
  children: ReactNode;
  maxPickableDays: DatePageFilterProps['maxPickableDays'];
}

export function DomainOverviewPageProviders({
  children,
  maxPickableDays,
}: DomainOverviewPageProvidersProps) {
  const organization = useOrganization();
  const {view} = useDomainViewFilters();

  return (
    <NoProjectMessage organization={organization}>
      <PageFiltersContainer maxPickableDays={maxPickableDays} storageNamespace={view}>
        <SentryDocumentTitle title={OVERVIEW_PAGE_TITLE} orgSlug={organization.slug}>
          {children}
        </SentryDocumentTitle>
      </PageFiltersContainer>
    </NoProjectMessage>
  );
}
