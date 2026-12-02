import {useQuery} from '@tanstack/react-query';

import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {dashboardsApiOptions} from 'sentry/utils/dashboards/dashboardsApiOptions';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SavedFormula} from 'sentry/views/explore/hooks/useGetSavedFormulas';
import {
  SavedQuery,
  type ReadableSavedQuery,
} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {getSavedQueryTraceItemUrl} from 'sentry/views/explore/utils';

const MAX_USAGES = 10;

function hasMore(link: string | undefined) {
  return Boolean(parseLinkHeader(link ?? null).next?.results);
}

/**
 * Lists the saved queries and dashboards that call a formula, so they can be
 * updated before the formula is deleted out from under them.
 */
export function FormulaUsages({formula}: {formula: SavedFormula}) {
  const organization = useOrganization();

  const savedQueries = useQuery({
    ...apiOptions.as<ReadableSavedQuery[]>()(
      '/organizations/$organizationIdOrSlug/explore/saved/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {formula: formula.name, per_page: MAX_USAGES},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
  });

  const dashboards = useQuery({
    ...dashboardsApiOptions(organization, {
      query: {formula: formula.name, per_page: MAX_USAGES},
    }),
    select: selectJsonWithHeaders,
  });

  if (savedQueries.isPending || dashboards.isPending) {
    return <LoadingIndicator size={24} />;
  }

  if (savedQueries.isError || dashboards.isError) {
    return (
      <Text variant="danger">
        {t('Unable to check which queries and dashboards use this formula.')}
      </Text>
    );
  }

  // Queries without a query can't be opened, so there is nothing to link to.
  const queries = savedQueries.data.json.filter(
    query => Array.isArray(query.query) && query.query.length > 0
  );
  const dashboardItems = dashboards.data.json;

  if (queries.length === 0 && dashboardItems.length === 0) {
    return (
      <Text variant="muted">{t('No saved queries or dashboards use this formula.')}</Text>
    );
  }

  return (
    <Stack gap="md">
      <Text>
        {t(
          'These use this formula and will stop working once it is deleted. Update them first.'
        )}
      </Text>
      {queries.length > 0 && (
        <Stack gap="xs">
          <Text bold>{t('Saved Queries')}</Text>
          {queries.map(query => (
            <Link
              key={query.id}
              to={getSavedQueryTraceItemUrl({
                savedQuery: new SavedQuery(query),
                organization,
              })}
            >
              {query.name}
            </Link>
          ))}
          {hasMore(savedQueries.data.headers.Link) && (
            <Text variant="muted">
              {tct('And more, showing the first [count].', {count: MAX_USAGES})}
            </Text>
          )}
        </Stack>
      )}
      {dashboardItems.length > 0 && (
        <Stack gap="xs">
          <Text bold>{t('Dashboards')}</Text>
          {dashboardItems.map(dashboard => (
            <Link
              key={dashboard.id}
              to={`/organizations/${organization.slug}/dashboard/${dashboard.id}/`}
            >
              {dashboard.title}
            </Link>
          ))}
          {hasMore(dashboards.data.headers.Link) && (
            <Text variant="muted">
              {tct('And more, showing the first [count].', {count: MAX_USAGES})}
            </Text>
          )}
        </Stack>
      )}
    </Stack>
  );
}
