import {useCallback, useMemo} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  HeatMapWidgetVisualization,
  type HeatMapOverlayLine,
  type HeatMapSelectionMenuParams,
  type HeatMapZoomContext,
} from 'sentry/views/dashboards/widgets/heatMapWidget/heatMapWidgetVisualization';
import {HeatMap} from 'sentry/views/dashboards/widgets/heatMapWidget/plottables/heatMap';
import {plottablesCanBeVisualized} from 'sentry/views/dashboards/widgets/plottablesCanBeVisualized';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {
  parseAsChartSelection,
  useChartSelection,
} from 'sentry/views/explore/components/attributeBreakdowns/chartSelectionContext';
import {FloatingTriggerMenu} from 'sentry/views/explore/components/attributeBreakdowns/floatingTrigger';
import {Tab} from 'sentry/views/explore/hooks/useTab';
import {useQueryParamsQuery} from 'sentry/views/explore/queryParams/context';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {
  isVisualizeFunction,
  type Visualize,
} from 'sentry/views/explore/queryParams/visualize';
import {HEATMAP_AGGREGATE} from 'sentry/views/explore/utils/heatMapAggregate';
import {setExploreAttributeBounds} from 'sentry/views/explore/utils/setExploreAttributeBounds';
import {SpanFields} from 'sentry/views/insights/types';

import type {SpansHeatMapResult} from './useSpansHeatMaps';

export const SPANS_HEAT_MAP_Y_AXES = [
  SpanFields.SPAN_DURATION,
  SpanFields.SPAN_SELF_TIME,
] as const;

export const SPANS_HEAT_MAP_PERCENTILES = ['p99', 'p75', 'p50'] as const;

export type SpansHeatMapYAxis = (typeof SPANS_HEAT_MAP_Y_AXES)[number];

export function canUseSpansHeatMap(organization: Organization) {
  return organization.features.includes('explore-dev-features');
}

export function getSpansHeatMapYAxis(
  visualize: Visualize
): SpansHeatMapYAxis | undefined {
  if (
    !isVisualizeFunction(visualize) ||
    visualize.parsedFunction?.name !== HEATMAP_AGGREGATE
  ) {
    return undefined;
  }
  const attribute = visualize.parsedFunction.arguments[0] || SpanFields.SPAN_DURATION;
  return SPANS_HEAT_MAP_Y_AXES.find(yAxis => yAxis === attribute);
}

export function isSpansHeatMap(visualize: Visualize, organization: Organization) {
  return (
    canUseSpansHeatMap(organization) &&
    !defined(visualize.chartGroup) &&
    defined(getSpansHeatMapYAxis(visualize))
  );
}

interface SpansHeatMapProps {
  chartIndex: number;
  heatMap: SpansHeatMapResult;
  yAxis: SpansHeatMapYAxis;
}

export function SpansHeatMap({chartIndex, heatMap, yAxis}: SpansHeatMapProps) {
  const organization = useOrganization();
  const {data, percentiles, error, isPending} = heatMap;
  const plottables = useMemo<[HeatMap] | null>(
    () => (data ? [new HeatMap(data)] : null),
    [data]
  );
  const overlayLines = useMemo<HeatMapOverlayLine[]>(
    () =>
      SPANS_HEAT_MAP_PERCENTILES.flatMap(aggregate => {
        const timeSeries = percentiles?.find(
          series => series.yAxis === `${aggregate}(${yAxis})`
        );
        return timeSeries
          ? [
              {
                name: aggregate,
                values: timeSeries.values.map(({timestamp, value}) => ({
                  timestamp,
                  value,
                })),
              },
            ]
          : [];
      }),
    [percentiles, yAxis]
  );
  const userQuery = useQueryParamsQuery();
  const {chartSelection, setChartSelection} = useChartSelection();
  const [, setSelectionParams] = useQueryStates(
    {
      query: parseAsString,
      cursor: parseAsString,
      aggregateCursor: parseAsString,
      start: parseAsString,
      end: parseAsString,
      statsPeriod: parseAsString,
      mode: parseAsString,
      table: parseAsString,
      chartSelection: parseAsChartSelection,
    },
    {scroll: false}
  );

  // Each selection action has to land in a single URL write, a separate query
  // params write would race and clobber the other changes.
  const handleZoom = useCallback(
    ({timestampStart, timestampEnd, valueMin, valueMax}: HeatMapZoomContext) => {
      setSelectionParams({
        query: setExploreAttributeBounds(userQuery, yAxis, valueMin, valueMax),
        cursor: null,
        aggregateCursor: null,
        start: getUtcDateString(Math.floor(timestampStart / 60_000) * 60_000),
        end: getUtcDateString(Math.ceil(timestampEnd / 60_000) * 60_000),
        statsPeriod: null,
        chartSelection: null,
      });
    },
    [setSelectionParams, userQuery, yAxis]
  );

  const handleCompareAttributeBreakdowns = useCallback(
    ({timestampStart, timestampEnd, valueMin, valueMax}: HeatMapZoomContext) => {
      setSelectionParams({
        mode: Mode.SAMPLES,
        table: Tab.ATTRIBUTE_BREAKDOWNS,
        chartSelection: {
          chartIndex,
          selection: {
            panelId: HEATMAP_SELECTION_PANEL_ID,
            range: [timestampStart, timestampEnd],
          },
          yRange: [valueMin, valueMax],
        },
      });
    },
    [chartIndex, setSelectionParams]
  );

  const renderSelectionMenu = useCallback(
    ({selection: region, clearSelection, hideMenu}: HeatMapSelectionMenuParams) => (
      <FloatingTriggerMenu
        onZoomIn={() => {
          trackAnalytics('explore.floating_trigger.zoom_in', {organization});
          clearSelection();
          handleZoom(region);
        }}
        onCompareAttributeBreakdowns={() => {
          trackAnalytics('explore.floating_trigger.compare_attribute_breakdowns', {
            organization,
          });
          hideMenu();
          handleCompareAttributeBreakdowns(region);
        }}
        onClearSelection={() => {
          clearSelection();
          if (chartSelection?.chartIndex === chartIndex) {
            setChartSelection(null);
          }
        }}
      />
    ),
    [
      chartIndex,
      chartSelection,
      handleCompareAttributeBreakdowns,
      handleZoom,
      organization,
      setChartSelection,
    ]
  );

  if (error) {
    return <Widget.WidgetError error={error} />;
  }
  if (isPending || plottables === null) {
    return <HeatMapWidgetVisualization.LoadingPlaceholder />;
  }
  if (!plottablesCanBeVisualized(plottables)) {
    return <HeatMapWidgetVisualization.NoData />;
  }
  return (
    <HeatMapWidgetVisualization
      plottables={plottables}
      overlayLines={overlayLines}
      renderSelectionMenu={renderSelectionMenu}
      showConfidence={organization.features.includes(
        'data-browsing-time-series-confidence'
      )}
      showCursor
    />
  );
}

const HEATMAP_SELECTION_PANEL_ID = 'heatmap';
