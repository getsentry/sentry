import {useMemo} from 'react';
import * as Sentry from '@sentry/react';
import {useQueryState} from 'nuqs';

import {toast} from '@sentry/scraps/toast';

import {openSaveQueryModal} from 'sentry/actionCreators/modal';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {parseFunction, prettifyParsedFunction} from 'sentry/utils/discover/fields';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {formatTraceMetricsFunction} from 'sentry/views/dashboards/datasetConfig/traceMetrics';
import {useGetSavedQuery} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {
  isVisualize,
  isVisualizeEquation,
  isVisualizeFunction,
} from 'sentry/views/explore/queryParams/visualize';
import {getVisualizeLabel} from 'sentry/views/explore/toolbar/toolbarVisualize';
import {getSaveAsAlertMenuItem} from 'sentry/views/explore/utils/saveAsAlertMenuItem';
import {getAlertsUrl} from 'sentry/views/insights/common/utils/getAlertsUrl';

import {useAddMetricToDashboard} from './hooks/useAddMetricToDashboard';
import {useSaveMetricsMultiQuery} from './hooks/useSaveMetricsMultiQuery';
import {useTopMetricProjectIds} from './hooks/useTopMetricProjectIds';
import {
  canUseMetricsAlertsUI,
  canUseMetricsEquationsInAlerts,
  canUseMetricsSavedQueriesUI,
} from './metricsFlags';
import {
  useMetricsQueryParamsHasTransformations,
  useMultiMetricsQueryParams,
} from './multiMetricsQueryParams';
import {getAggregatesMetricsTotalFilter, getEquationMetricsTotalFilter} from './utils';

interface UseSaveAsMetricItemsOptions {
  interval: string;
}

export function useSaveAsMetricItems(options: UseSaveAsMetricItemsOptions) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const pageFilters = usePageFilters();
  const {saveQuery, updateQuery} = useSaveMetricsMultiQuery();
  const [id] = useQueryState('id', parseAsScalar);
  const {data: savedQuery} = useGetSavedQuery(id ?? undefined);

  const metricQueries = useMultiMetricsQueryParams();
  const hasTransformations = useMetricsQueryParamsHasTransformations();
  const {addToDashboard} = useAddMetricToDashboard();

  const selectedProject =
    projects.length === 1
      ? projects[0]
      : projects.find(p => p.id === `${pageFilters.selection.projects[0]}`);

  const alertableMetricQueries = useMemo(
    () =>
      metricQueries
        // Alerts don't support histogram metrics yet
        .filter(metricQuery => metricQuery.metric.type !== 'histogram')
        .filter(
          metricQuery =>
            canUseMetricsEquationsInAlerts(organization) ||
            isVisualizeFunction(metricQuery.queryParams.visualizes[0]!)
        ),
    [metricQueries, organization]
  );

  const topProjectFilters = useMemo(
    () =>
      alertableMetricQueries.map(metricQuery => {
        const visualize = metricQuery.queryParams.visualizes[0]!;
        const metricFilter = isVisualizeEquation(visualize)
          ? getEquationMetricsTotalFilter(visualize.yAxis)
          : getAggregatesMetricsTotalFilter([visualize.yAxis]);
        const query = metricQuery.queryParams.query;
        return metricFilter && query ? `(${metricFilter}) (${query})` : metricFilter;
      }),
    [alertableMetricQueries]
  );

  const topMetricProjectIds = useTopMetricProjectIds({
    enabled:
      canUseMetricsAlertsUI(organization) &&
      projects.length > 1 &&
      (!selectedProject || pageFilters.selection.projects.length > 1),
    filters: topProjectFilters,
  });

  const saveAsItems = useMemo(() => {
    if (!canUseMetricsSavedQueriesUI(organization)) {
      return [];
    }

    const items = [];

    if (defined(id) && savedQuery?.isPrebuilt === false) {
      items.push({
        key: 'update-query',
        textValue: t('Existing Query'),
        label: <span>{t('Existing Query')}</span>,
        onAction: async () => {
          try {
            toast.loading(t('Updating query...'));
            await updateQuery();
            toast.success(t('Query updated successfully'));
            trackAnalytics('metrics.save_as', {
              save_type: 'update_query',
              ui_source: 'searchbar',
              organization,
            });
          } catch (error) {
            toast.error(t('Failed to update query'));
            Sentry.captureException(error);
          }
        },
      });
    }

    items.push({
      key: 'save-query',
      label: <span>{t('New Query')}</span>,
      textValue: t('New Query'),
      onAction: () => {
        trackAnalytics('metrics.save_query_modal', {
          action: 'open',
          save_type: 'save_new_query',
          ui_source: 'table',
          organization,
        });
        openSaveQueryModal({
          organization,
          saveQuery,
          source: 'table',
          traceItemDataset: TraceItemDataset.TRACEMETRICS,
        });
      },
    });

    return items;
  }, [id, savedQuery?.isPrebuilt, updateQuery, saveQuery, organization]);

  const saveAsAlertItems = useMemo(() => {
    if (!canUseMetricsAlertsUI(organization)) {
      return [];
    }

    const alertsUrls = alertableMetricQueries.map((metricQuery, index) => {
      const visualize = metricQuery.queryParams.visualizes[0]!;
      const project =
        projects.find(p => p.id === `${topMetricProjectIds[index]}`) ?? selectedProject;
      const yAxis = visualize.yAxis;

      const query = metricQuery.queryParams.query ?? '';
      let label = yAxis;
      if (isVisualizeFunction(visualize)) {
        const func = parseFunction(yAxis);
        label = func ? prettifyParsedFunction(func) : yAxis;
      } else if (isVisualizeEquation(visualize)) {
        label = metricQuery.label ?? '';
      }

      return {
        key: `create-alert-${index}`,
        label,
        to: getAlertsUrl({
          project,
          query,
          pageFilters: pageFilters.selection,
          aggregate: yAxis,
          organization,
          dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
          interval: options.interval,
          eventTypes: [EventTypes.TRACE_ITEM_METRIC],
        }),
        onAction: () => {
          trackAnalytics('metrics.save_as', {
            save_type: 'alert',
            ui_source: 'searchbar',
            organization,
          });
        },
      };
    });

    return [
      getSaveAsAlertMenuItem({alertsUrls, submenu: true, disabled: hasTransformations}),
    ];
  }, [
    alertableMetricQueries,
    topMetricProjectIds,
    projects,
    selectedProject,
    organization,
    pageFilters,
    options.interval,
    hasTransformations,
  ]);

  const addToDashboardItems = useMemo(() => {
    return [
      {
        key: 'add-to-dashboard',
        label: t('Dashboard widget'),
        textValue: t('Dashboard widget'),
        submenu: true,
        children: [
          ...(metricQueries.length > 1
            ? [
                {
                  key: 'add-to-dashboard-all',
                  label: t('All Application Metrics'),
                  textValue: t('All Application Metrics'),
                  onAction: () => {
                    addToDashboard(metricQueries);
                  },
                },
              ]
            : []),
          ...metricQueries.map((metricQuery, index) => {
            const visualize = metricQuery.queryParams.visualizes[0]!;
            const label = isVisualizeFunction(visualize)
              ? `${metricQuery.label ?? getVisualizeLabel(index, isVisualizeEquation(visualize))}: ${formatTraceMetricsFunction(
                  metricQuery.queryParams.aggregateFields
                    .filter(isVisualize)
                    .map(v => v.yAxis)
                )}`
              : (metricQuery.label ?? '');
            return {
              key: `add-to-dashboard-${index}`,
              label,
              onAction: () => {
                addToDashboard(metricQuery);
              },
            };
          }),
        ],
      },
    ];
  }, [addToDashboard, metricQueries]);

  return useMemo(() => {
    return [...saveAsItems, ...saveAsAlertItems, ...addToDashboardItems];
  }, [saveAsItems, saveAsAlertItems, addToDashboardItems]);
}
