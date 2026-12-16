import {useMemo} from 'react';
import styled from '@emotion/styled';
import type {Location} from 'history';

import {openConfirmModal} from '@sentry/scraps/confirm';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Link} from '@sentry/scraps/link';
import {openModal} from '@sentry/scraps/modal/store';
import {Text} from '@sentry/scraps/text';

import {openAddToDashboardModal} from 'sentry/actionCreators/modal';
import {t, tct} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isEquation, stripEquationPrefix} from 'sentry/utils/discover/fields';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import * as qs from 'sentry/utils/url/qs';
import {safeURL} from 'sentry/utils/url/safeURL';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Dataset} from 'sentry/views/alerts/rules/metric/types';
import type {
  DashboardFilters,
  DashboardQueryPriority,
  Widget,
} from 'sentry/views/dashboards/types';
import {
  DashboardWidgetSource,
  PREBUILT_DASHBOARD_LABEL,
  WidgetType,
} from 'sentry/views/dashboards/types';
import {
  applyDashboardFilters,
  getWidgetDiscoverUrl,
  getWidgetIssueUrl,
  isUsingPerformanceScore,
  isWidgetEditable,
  performanceScoreTooltip,
  usesTimeSeriesData,
} from 'sentry/views/dashboards/utils';
import {getWidgetExploreUrl} from 'sentry/views/dashboards/utils/getWidgetExploreUrl';
import {getWidgetMetricsUrl} from 'sentry/views/dashboards/utils/getWidgetMetricsUrl';
import type {WidgetTimeSeries} from 'sentry/views/dashboards/utils/transformTimeSeriesResponse';
import {withGlobalFilterFallback} from 'sentry/views/dashboards/utils/withGlobalFilterFallback';
import {formatTimeSeriesLabelForWidgetQuery} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesLabelForWidgetQuery';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {getExploreUrl} from 'sentry/views/explore/utils';
import {getAlertsUrl} from 'sentry/views/insights/common/utils/getAlertsUrl';

import {
  DashboardWidgetQuerySelectorModal,
  modalCss,
} from './dashboardWidgetQuerySelectorModal';
import {getReferrer} from './genericWidgetQueries';

export const useTransactionsDeprecationWarning = ({
  widget,
  selection,
}: {
  selection: PageFilters;
  widget: Widget;
}): React.JSX.Element | null => {
  const organization = useOrganization();

  // memoize the URL to avoid recalculating it on every render
  const exploreUrl = useMemo(() => {
    if (
      widget.widgetType !== WidgetType.TRANSACTIONS ||
      !widget.exploreUrls ||
      widget.exploreUrls.length === 0
    ) {
      return null;
    }
    return createExploreUrl(widget.exploreUrls[0]!, selection, organization);
  }, [organization, widget.widgetType, widget.exploreUrls, selection]);

  if (
    !exploreUrl ||
    !organization.features.includes('performance-transaction-deprecation-banner')
  ) {
    return null;
  }

  return tct(
    'Transaction based widgets will soon be migrated to spans widgets. To see what your query could look like, open it in [explore:Explore].',
    {explore: <Link to={exploreUrl} />}
  );
};

const createExploreUrl = (
  baseUrl: string,
  selection: PageFilters,
  organization: Organization
): string => {
  const parsedUrl = safeURL(baseUrl);
  const queryParams = qs.parse(parsedUrl?.search ?? '');

  if (queryParams.aggregateField) {
    // we need to parse the aggregateField because it comes in stringified but needs to be passed in JSON format
    if (typeof queryParams.aggregateField === 'string') {
      queryParams.aggregateField = JSON.parse(queryParams.aggregateField);
    } else if (Array.isArray(queryParams.aggregateField)) {
      queryParams.aggregateField = queryParams.aggregateField.map(item =>
        JSON.parse(item)
      );
    }
  }
  return getExploreUrl({organization, selection, ...queryParams});
};

export const useDroppedColumnsWarning = (widget: Widget): React.JSX.Element | null => {
  if (!widget.changedReason) {
    return null;
  }

  const columnsDropped = [];
  const equationsDropped = [];
  const orderbyDropped = [];
  for (const changedReason of widget.changedReason) {
    if (changedReason.selected_columns.length > 0) {
      columnsDropped.push(...changedReason.selected_columns);
    }
    if (changedReason.equations) {
      equationsDropped.push(
        ...changedReason.equations.map(equation => equation.equation)
      );
    }
    if (changedReason.orderby) {
      orderbyDropped.push(
        ...changedReason.orderby.flatMap(orderby =>
          typeof orderby.reason === 'string' ? orderby.orderby : orderby.reason
        )
      );
    }
  }

  const orderbyDroppedWithoutNegation = orderbyDropped.map(orderby =>
    orderby.startsWith('-') ? orderby.replace('-', '') : orderby
  );
  const equationsDroppedParsed = equationsDropped.map(equation => {
    if (isEquation(equation)) {
      return stripEquationPrefix(equation);
    }
    return equation;
  });
  const combinedWarnings = [
    ...columnsDropped,
    ...equationsDroppedParsed,
    ...orderbyDroppedWithoutNegation,
  ];
  const allWarningsSet = new Set(combinedWarnings);
  const allWarnings = [...allWarningsSet];

  if (allWarnings.length > 0) {
    return (
      <div>
        <StyledText as="p">
          {tct(
            'This widget looks different because it was migrated to the spans dataset and [columns] is not supported.',
            {columns: allWarnings.join(', ')}
          )}
        </StyledText>
      </div>
    );
  }

  return null;
};

const StyledText = styled(Text)`
  padding-bottom: ${p => p.theme.space.xs};
`;

export function withMenuActionCallback(
  options: MenuItemProps[],
  callback: (key: string) => void
): MenuItemProps[] {
  return options.map(option => ({
    ...option,
    children: option.children && withMenuActionCallback(option.children, callback),
    onAction: () => {
      callback(option.key);
      option.onAction?.();
    },
  }));
}

export function getMenuOptions(
  dashboardFilters: DashboardFilters | undefined,
  organization: Organization,
  selection: PageFilters,
  widget: Widget,
  widgetLimitReached: boolean,
  hasEditAccess = true,
  isPrebuiltDashboard = false,
  location: Location,
  onDelete?: () => void,
  onDuplicate?: () => void,
  onEdit?: () => void,
  timeseriesResults?: WidgetTimeSeries[],
  onAskSeer?: () => void,
  queryPriority?: DashboardQueryPriority
) {
  const menuOptions: MenuItemProps[] = [];

  const disableTransactionEdit = widget.widgetType === WidgetType.TRANSACTIONS;

  const prebuiltDashboardMessages = isPrebuiltDashboard
    ? {
        edit: tct('Widgets on [label] dashboards cannot be edited.', {
          label: PREBUILT_DASHBOARD_LABEL,
        }),
        duplicate: tct('Widgets on [label] dashboards cannot be duplicated.', {
          label: PREBUILT_DASHBOARD_LABEL,
        }),
        delete: tct('Widgets on [label] dashboards cannot be deleted.', {
          label: PREBUILT_DASHBOARD_LABEL,
        }),
      }
    : undefined;

  if (
    organization.features.includes('discover-basic') &&
    widget.widgetType &&
    [WidgetType.ERRORS, WidgetType.TRANSACTIONS].includes(widget.widgetType)
  ) {
    const optionDisabled = isUsingPerformanceScore(widget);
    // Open Widget in Discover
    if (widget.queries.length) {
      const discoverPath = getWidgetDiscoverUrl(
        widget,
        dashboardFilters,
        selection,
        organization
      );
      menuOptions.push({
        key: 'open-in-discover',
        label: t('Open in Explore'),
        to: optionDisabled
          ? undefined
          : widget.queries.length === 1
            ? discoverPath
            : undefined,
        tooltip: isUsingPerformanceScore(widget) ? performanceScoreTooltip : null,
        tooltipOptions: {disabled: !optionDisabled},
        disabled: optionDisabled,
        showDetailsInOverlay: true,
        onAction: () => {
          if (widget.queries.length === 1) {
            trackAnalytics('dashboards_views.open_in_discover.opened', {
              organization,
              widget_type: widget.displayType,
            });
            return;
          }

          trackAnalytics('dashboards_views.query_selector.opened', {
            organization,
            widget_type: widget.displayType,
          });
          openModal(
            props => (
              <DashboardWidgetQuerySelectorModal
                {...props}
                organization={organization}
                widget={widget}
                dashboardFilters={dashboardFilters}
              />
            ),
            {closeEvents: 'escape-key', modalCss}
          );
        },
      });
    }
  }

  if (
    organization.features.includes('visibility-explore-view') &&
    (widget.widgetType === WidgetType.SPANS || widget.widgetType === WidgetType.LOGS)
  ) {
    const multiQueryUnsupported = widget.queries.length > 1;

    menuOptions.push({
      key: 'open-in-explore',
      label: t('Open in Explore'),
      disabled: multiQueryUnsupported,
      tooltip: multiQueryUnsupported
        ? t('Explore does not support multiple queries for this dataset')
        : undefined,
      to: multiQueryUnsupported
        ? undefined
        : (getWidgetExploreUrl(
            widget,
            dashboardFilters,
            selection,
            organization,
            widget.queries.some(q => q.aggregates.length > 0)
              ? Mode.AGGREGATE
              : Mode.SAMPLES,
            getReferrer(widget.displayType),
            queryPriority
          ) ?? undefined),
    });
  }

  if (
    widget.widgetType === WidgetType.SPANS &&
    usesTimeSeriesData(widget.displayType) &&
    timeseriesResults?.length
  ) {
    const newAlertLabel = t('Create a Monitor for');

    const alertMenuOptions = timeseriesResults
      .map(({timeSeries, seriesName, queryIndex}, index) => {
        const widgetQuery = widget.queries[queryIndex];

        if (!widgetQuery || timeSeries.meta.isOther || isEquation(timeSeries.yAxis)) {
          return null;
        }

        const label = formatTimeSeriesLabelForWidgetQuery(
          timeSeries,
          widget,
          widgetQuery
        );

        const baseQuery =
          applyDashboardFilters({
            baseQuery: widgetQuery.conditions,
            dashboardFilters: withGlobalFilterFallback(
              dashboardFilters,
              widgetQuery.globalFilterFallback
            ),
            widgetType: widget.widgetType,
          }) ?? '';

        // Add group-by values as filters to the alert query
        const search = new MutableSearch(baseQuery);
        for (const group of timeSeries.groupBy ?? []) {
          if (group.value !== null && !Array.isArray(group.value)) {
            search.addFilterValue(group.key, String(group.value));
          }
        }

        return {
          key: `create-alert-${seriesName}-${index}`,
          label: (
            <Text ellipsis style={{maxWidth: 400}}>
              {label}
            </Text>
          ),
          textValue: label,
          tooltip: label,
          to: getAlertsUrl({
            query: search.formatString(),
            aggregate: timeSeries.yAxis,
            dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
            pageFilters: selection,
            organization,
            referrer: getReferrer(widget.displayType),
          }),
        } satisfies MenuItemProps;
      })
      .filter(Boolean) as MenuItemProps[];

    if (alertMenuOptions.length > 0) {
      menuOptions.push({
        key: 'create-alert',
        label: newAlertLabel,
        submenu: true,
        children: alertMenuOptions,
      });
    }
  }

  if (widget.widgetType === WidgetType.TRACEMETRICS) {
    menuOptions.push({
      key: 'open-in-metrics',
      label: t('Open in Explore'),
      to: getWidgetMetricsUrl(
        widget,
        dashboardFilters,
        selection,
        organization,
        queryPriority
      ),
      onAction: () => {
        trackAnalytics('dashboards_views.open_in_metrics.opened', {
          organization,
          widget_type: widget.displayType,
        });
      },
    });
  }

  if (widget.widgetType === WidgetType.ISSUE) {
    const issuesLocation = getWidgetIssueUrl(
      widget,
      dashboardFilters,
      selection,
      organization
    );

    menuOptions.push({
      key: 'open-in-issues',
      label: t('Open in Issues'),
      to: issuesLocation,
    });
  }

  if (onAskSeer) {
    menuOptions.push({key: 'ask-seer', label: t('Ask Seer'), onAction: onAskSeer});
  }

  menuOptions.push({
    key: 'add-to-dashboard',
    label: t('Add to Dashboard'),
    disabled: disableTransactionEdit,
    tooltip: disableTransactionEdit
      ? t('This dataset is no longer supported. Please use the Spans dataset.')
      : undefined,
    onAction: () => {
      openAddToDashboardModal({
        organization,
        location,
        selection,
        widgets: [{...widget, id: undefined, dashboardId: undefined, layout: undefined}],
        actions: ['add-and-stay-on-current-page', 'open-in-widget-builder'],
        source: DashboardWidgetSource.DASHBOARDS,
      });
    },
  });
  if (onDuplicate) {
    menuOptions.push({
      key: 'duplicate-widget',
      label: t('Duplicate Widget'),
      onAction: onDuplicate,
      tooltip: disableTransactionEdit
        ? t('This dataset is no longer supported. Please use the Spans dataset.')
        : prebuiltDashboardMessages?.duplicate,
      disabled: widgetLimitReached || !hasEditAccess || disableTransactionEdit,
    });
  }

  if (onEdit) {
    menuOptions.push({
      key: 'edit-widget',
      label: t('Edit Widget'),
      onAction: onEdit,
      disabled: !hasEditAccess || !isWidgetEditable(widget.displayType),
      tooltip: isWidgetEditable(widget.displayType)
        ? prebuiltDashboardMessages?.edit
        : t('Static widgets from the widget library cannot be edited.'),
    });
  }

  if (onDelete) {
    menuOptions.push({
      key: 'delete-widget',
      label: t('Delete Widget'),
      priority: 'danger',
      onAction: () => {
        openConfirmModal({
          message: t('Are you sure you want to delete this widget?'),
          priority: 'danger',
          onConfirm: onDelete,
        });
      },
      disabled: !hasEditAccess,
      tooltip: prebuiltDashboardMessages?.delete,
    });
  }

  return menuOptions;
}
