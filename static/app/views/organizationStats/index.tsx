import {useCallback, type ReactNode} from 'react';
import {useNavigate} from 'react-router';
import type {LocationDescriptorObject} from 'history';
import moment from 'moment-timezone';
import {parseAsString} from 'nuqs';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Grid} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import type {DateTimeObject} from 'sentry/components/charts/utils';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {DATA_CATEGORY_INFO, DEFAULT_STATS_PERIOD} from 'sentry/constants';
import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {DataCategory, type DataCategoryInfo} from 'sentry/types/core';
import type {Project} from 'sentry/types/project';
import {omit} from 'sentry/utils/object/omit';
import {pick} from 'sentry/utils/object/pick';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {makeProjectsPathname} from 'sentry/utils/url/projectPathnames';
import * as qs from 'sentry/utils/url/qs';
import {loadQueryParams} from 'sentry/utils/url/queryParamsFromLocation';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  canUseMetricsStatsBytesUI,
  canUseMetricsStatsUI,
} from 'sentry/views/explore/metrics/metricsFlags';
import {getPerformanceBaseUrl} from 'sentry/views/performance/utils';

import {StatsHeader as HeaderTabs} from './header';
import type {OrganizationStatsProps} from './types';
import type {ChartDataTransform} from './usageChart';
import {CHART_OPTIONS_DATACATEGORY} from './usageChart';
import {UsageStatsOrganization as UsageStatsOrg} from './usageStatsOrg';
import {UsageStatsProjects} from './usageStatsProjects';

const OverrideStatsBanner = OverrideOrDefault({
  overrideName: 'component:org-stats-banner',
});
const OverrideOrgStatsProfilingBanner = OverrideOrDefault({
  overrideName: 'component:org-stats-profiling-banner',
});

export const PAGE_QUERY_PARAMS = [
  // From DatePageFilter
  'statsPeriod',
  'start',
  'end',
  'utc',
  // From data category selector
  'dataCategory',
  // From UsageOrganizationStats
  'transform',
  // From UsageProjectStats
  'sort',
  'query',
  'cursor',
  'spikeCursor',
  // From show data discarded on client toggle
  'clientDiscard',
];

const pageStateParsers = {
  clientDiscard: parseAsString,
  cursor: parseAsScalar,
  dataCategory: parseAsString,
  query: parseAsScalar,
  sort: parseAsScalar,
  transform: parseAsScalar,
};

type PageStateOnUrl = {
  clientDiscard?: boolean;
  cursor?: string;
  dataCategory?: DataCategory;
  query?: string;
  sort?: string;
  transform?: ChartDataTransform;
};

type SetStateOnUrl = (
  nextState: PageStateOnUrl,
  options?: {willUpdateRouter?: boolean}
) => LocationDescriptorObject;

/**
 * Values derived from the URL / page filters that are passed to the usage
 * stats org component. Used by the "component:enhanced-org-stats" override
 * to render its own usage stats component.
 */
type UsageStatsOrgRenderArgs = {
  chartTransform: string | undefined;
  clientDiscard: boolean;
  dataCategory: DataCategoryInfo['plural'];
  dataCategoryApiName: DataCategoryInfo['name'];
  dataCategoryName: DataCategoryInfo['titleName'];
  dataDatetime: DateTimeObject;
  handleChangeState: SetStateOnUrl;
  isSingleProject: boolean;
  projectIds: number[];
};

type OrganizationStatsInnerProps = OrganizationStatsProps & {
  /**
   * Replaces the default usage stats org component.
   * Used by the "component:enhanced-org-stats" override.
   */
  renderUsageStatsOrg?: (args: UsageStatsOrgRenderArgs) => ReactNode;
  /**
   * Whether to show the Transactions category, e.g. when the org is billed
   * for transactions. Without it, Transactions is hidden when the org has
   * `spans-usage-tracking`.
   */
  showTransactions?: boolean;
};

function getDataCategoryInfo(dataCategoryPlural: string | null): DataCategoryInfo {
  const categories = Object.values(DATA_CATEGORY_INFO);
  // Only consider categories that are shown in the usage chart (showExternalStats).
  // Categories that don't have showExternalStats (e.g. monitorSeats) are not
  // present in CHART_OPTIONS_DATACATEGORY and would cause a crash in UsageChart.
  const info = categories.find(
    c => c.plural === dataCategoryPlural && c.statsInfo.showExternalStats
  );

  // Default to errors
  return info ?? DATA_CATEGORY_INFO.error;
}

export function getDataDatetime(
  params: OrganizationStatsProps['selection']['datetime']
): DateTimeObject {
  const {
    start,
    end,
    statsPeriod,
    utc: utcString,
  } = normalizeDateTimeParams(params, {
    allowEmptyPeriod: true,
    allowAbsoluteDatetime: true,
    allowAbsolutePageDatetime: true,
  });

  if (!statsPeriod && !start && !end) {
    return {period: DEFAULT_STATS_PERIOD};
  }

  // Following getParams, statsPeriod will take priority over start/end
  if (statsPeriod) {
    return {period: statsPeriod};
  }

  const utc = utcString === 'true';
  if (start && end) {
    // Treat start/end URL params as UTC (consistent with DatePageFilter)
    return {start: moment.utc(start).format(), end: moment.utc(end).format(), utc};
  }

  return {period: DEFAULT_STATS_PERIOD};
}

function CategoryPageControl({
  organization,
  dataCategory,
  setStateOnUrl,
  showTransactions,
}: {
  dataCategory: DataCategoryInfo['plural'];
  organization: OrganizationStatsProps['organization'];
  setStateOnUrl: SetStateOnUrl;
  showTransactions?: boolean;
}) {
  const isSelfHostedErrorsOnly = ConfigStore.get('isSelfHostedErrorsOnly');

  const hasProfiling = organization.features.includes('continuous-profiling');
  const hasProfilingStats = organization.features.includes('continuous-profiling-stats');

  const options = CHART_OPTIONS_DATACATEGORY.filter(opt => {
    if (isSelfHostedErrorsOnly) {
      return opt.value === DataCategory.ERRORS;
    }
    if (opt.value === DataCategory.REPLAYS) {
      return organization.features.includes('session-replay');
    }
    if (opt.value === DataCategory.SPANS) {
      return organization.features.includes('span-stats');
    }
    if (opt.value === DataCategory.TRANSACTIONS) {
      return showTransactions ?? !organization.features.includes('spans-usage-tracking');
    }
    if ([DataCategory.SEER_AUTOFIX, DataCategory.SEER_SCANNER].includes(opt.value)) {
      return (
        organization.features.includes('seer-billing') &&
        organization.features.includes('seer-added')
      );
    }
    if ([DataCategory.LOG_BYTE].includes(opt.value)) {
      return organization.features.includes('ourlogs-enabled');
    }
    if ([DataCategory.LOG_ITEM].includes(opt.value)) {
      return organization.features.includes('explore-dev-features');
    }
    if ([DataCategory.TRACE_METRICS].includes(opt.value)) {
      return canUseMetricsStatsUI(organization);
    }
    if ([DataCategory.TRACE_METRIC_BYTE].includes(opt.value)) {
      return canUseMetricsStatsBytesUI(organization);
    }
    if (
      [DataCategory.PROFILE_DURATION, DataCategory.PROFILE_DURATION_UI].includes(
        opt.value
      )
    ) {
      return hasProfiling || hasProfilingStats;
    }
    if (opt.value === DataCategory.PROFILES) {
      return !hasProfilingStats;
    }
    if (opt.value === DataCategory.INSTALLABLE_BUILD) {
      return organization.features.includes('expose-category-installable-build');
    }
    if (opt.value === DataCategory.SESSION_ITEM) {
      return organization.features.includes('sessions-v2-ingest');
    }
    return true;
  }).map(opt => {
    if ((hasProfiling || hasProfilingStats) && opt.value === DataCategory.PROFILES) {
      return {...opt, label: `${opt.label} (legacy)`};
    }
    return opt;
  });

  return (
    <Grid
      columns={{zero: 'minmax(0, 1fr)', xl: 'minmax(0, max-content)'}}
      width={{zero: '100%', xl: 'max-content'}}
    >
      <PageFilterBar>
        <ProjectPageFilter />
        <CompactSelect
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} prefix={t('Category')} />
          )}
          value={dataCategory}
          options={options}
          onChange={opt => setStateOnUrl({dataCategory: opt.value})}
        />
        <DatePageFilter />
      </PageFilterBar>
    </Grid>
  );
}

export function OrganizationStatsInner({
  location,
  navigate,
  organization,
  selection,
  renderUsageStatsOrg,
  showTransactions,
}: OrganizationStatsInnerProps) {
  const pageState = loadQueryParams(pageStateParsers, location.query);
  const dataCategoryInfo = getDataCategoryInfo(pageState.dataCategory);
  const dataCategory = dataCategoryInfo.plural;
  const dataCategoryName = dataCategoryInfo.titleName;
  const dataCategoryApiName = dataCategoryInfo.name;
  const dataDatetime = getDataDatetime(selection.datetime);
  const clientDiscard = pageState.clientDiscard === 'true';
  // Validation and type-casting should be handled by chart
  const chartTransform = pageState.transform ?? undefined;
  // Validation and type-casting should be handled by table
  const tableSort = pageState.sort ?? undefined;
  const tableQuery = pageState.query ?? undefined;
  const tableCursor = pageState.cursor ?? undefined;
  // Project selection from GlobalSelectionHeader
  const projectIds = selection.projects;
  const isSingleProject = projectIds.length === 1 && !projectIds.includes(-1);

  const getNextLocations = useCallback(
    (project: Project): Record<string, LocationDescriptorObject> => {
      const nextLocation: LocationDescriptorObject = {
        ...location,
        query: {...location.query, project: project.id},
      };

      // Do not leak out page-specific keys
      nextLocation.query = omit(nextLocation.query, PAGE_QUERY_PARAMS);

      return {
        performance: {
          ...nextLocation,
          pathname: getPerformanceBaseUrl(organization.slug),
        },
        projectDetail: {
          ...nextLocation,
          pathname: makeProjectsPathname({path: `/${project.slug}/`, organization}),
        },
        issueList: {
          ...nextLocation,
          pathname: `/organizations/${organization.slug}/issues/`,
        },
        settings: {pathname: `/settings/${organization.slug}/projects/${project.slug}/`},
      };
    },
    [location, organization]
  );

  /**
   * See PAGE_QUERY_PARAMS for list of accepted keys on nextState
   */
  const setStateOnUrl = useCallback<SetStateOnUrl>(
    (nextState, options = {willUpdateRouter: true}) => {
      const nextQueryParams = pick(nextState, PAGE_QUERY_PARAMS);

      const nextLocation = {...location, query: {...location?.query, ...nextQueryParams}};

      if (options.willUpdateRouter) {
        navigate({
          pathname: location.pathname,
          hash: location.hash,
          search: qs.stringifySearch(nextLocation.query),
        });
      }

      return nextLocation;
    },
    [location, navigate]
  );

  const usageStatsOrgArgs: UsageStatsOrgRenderArgs = {
    projectIds,
    isSingleProject,
    dataCategory,
    dataCategoryName,
    dataCategoryApiName,
    dataDatetime,
    chartTransform,
    clientDiscard,
    handleChangeState: setStateOnUrl,
  };

  const showProfilingBanner = dataCategory === 'profiles';

  return (
    <SentryDocumentTitle title={t('Usage Stats')} orgSlug={organization.slug}>
      <NoProjectMessage organization={organization}>
        <PageFiltersContainer>
          <HeaderTabs organization={organization} activeTab="stats" />
          <div>
            <Layout.Main width="full">
              <OverrideStatsBanner organization={organization} />
              <Flex justify="between" align="center" marginBottom="xl" gap="xs">
                <CategoryPageControl
                  organization={organization}
                  dataCategory={dataCategory}
                  setStateOnUrl={setStateOnUrl}
                  showTransactions={showTransactions}
                />
              </Flex>
              {showProfilingBanner && <OverrideOrgStatsProfilingBanner />}
              <div>
                <ErrorBoundary mini>
                  {renderUsageStatsOrg ? (
                    renderUsageStatsOrg(usageStatsOrgArgs)
                  ) : (
                    <UsageStatsOrg
                      projectIds={projectIds}
                      organization={organization}
                      dataCategory={dataCategory}
                      dataCategoryName={dataCategoryName}
                      dataCategoryApiName={dataCategoryApiName}
                      dataDatetime={dataDatetime}
                      chartTransform={chartTransform}
                      clientDiscard={clientDiscard}
                      handleChangeState={setStateOnUrl}
                    />
                  )}
                </ErrorBoundary>
              </div>
              <ErrorBoundary mini>
                <UsageStatsProjects
                  dataCategory={dataCategoryInfo}
                  isSingleProject={isSingleProject}
                  projectIds={projectIds}
                  dataDatetime={dataDatetime}
                  tableSort={tableSort}
                  tableQuery={tableQuery}
                  tableCursor={tableCursor}
                  handleChangeState={setStateOnUrl}
                  getNextLocations={getNextLocations}
                />
              </ErrorBoundary>
            </Layout.Main>
          </div>
        </PageFiltersContainer>
      </NoProjectMessage>
    </SentryDocumentTitle>
  );
}

const OverrideOrgStats = OverrideOrDefault({
  overrideName: 'component:enhanced-org-stats',
  defaultComponent: OrganizationStatsInner,
});

export default function OrganizationStats() {
  const location = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const pageFilters = usePageFilters();
  return (
    <OverrideOrgStats
      location={location}
      navigate={navigate}
      organization={organization}
      selection={pageFilters.selection}
    />
  );
}
