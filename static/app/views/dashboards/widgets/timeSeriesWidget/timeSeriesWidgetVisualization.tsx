import {Fragment, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {mergeRefs} from '@react-aria/utils';
import {IconWarning} from '@sentry/icons/warning';
import type {SeriesOption, XAXisComponentOption, YAXisComponentOption} from 'echarts';
import type {
  CallbackDataParams,
  TooltipFormatterCallback,
  TopLevelFormatterParams,
} from 'echarts/types/dist/shared';

import type {CSS} from '@sentry/scraps/cssTypes';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {useRenderToString} from '@sentry/scraps/renderToString';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import type {
  AnnotationClickHandler,
  AnnotationCount,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {useBarsPerAnnotationBucket} from 'sentry/components/charts/bands/annotationBucketSize';
import {BAND_Y_AXIS, type BandBucket} from 'sentry/components/charts/bands/bandShapes';
import {useBandTooltips} from 'sentry/components/charts/bands/bandTooltip';
import {mergeChartBands} from 'sentry/components/charts/bands/mergeChartBands';
import {useAnnotationBand} from 'sentry/components/charts/bands/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import type {LegendItem} from 'sentry/components/charts/chartLegend';
import {ChartLegend} from 'sentry/components/charts/chartLegend';
import {getFormatter} from 'sentry/components/charts/components/tooltip';
import {useAnnotationMarkers} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {
  useChartXRangeSelection,
  type ChartXRangeSelectionProps,
} from 'sentry/components/charts/useChartXRangeSelection';
import {useChartZoom} from 'sentry/components/charts/useChartZoom';
import {isChartHovered} from 'sentry/components/charts/utils';
import {useDroppedDataBand} from 'sentry/components/droppedData/band/useDroppedDataBand';
import type {DroppedDataProps} from 'sentry/components/droppedData/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {
  EChartClickHandler,
  EChartDataZoomHandler,
  EChartDownplayHandler,
  EChartHighlightHandler,
  EChartLegendSelectChangeHandler,
  ECharts,
  ReactEchartsRef,
} from 'sentry/types/echarts';
import {toArray} from 'sentry/utils/array/toArray';
import {getUserTimezone} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {RangeMap, type Range} from 'sentry/utils/number/rangeMap';
import {mergeTimeRanges} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useWidgetSyncContext} from 'sentry/views/dashboards/contexts/widgetSyncContext';
import {getAxisRange, type AxisRange} from 'sentry/views/dashboards/utils/axisRange';
import {NO_PLOTTABLE_VALUES} from 'sentry/views/dashboards/widgets/common/settings';
import type {
  LegendSelection,
  Release,
} from 'sentry/views/dashboards/widgets/common/types';
import {WidgetLoadingPanel} from 'sentry/views/dashboards/widgets/common/widgetLoadingPanel';
import {WidgetNoDataPanel} from 'sentry/views/dashboards/widgets/common/widgetNoDataPanel';
import {plottablesCanBeVisualized} from 'sentry/views/dashboards/widgets/plottablesCanBeVisualized';
import {useReleaseBubbles} from 'sentry/views/explore/releases/releaseBubbles/useReleaseBubbles';
import {makeReleaseDrawerPathname} from 'sentry/views/explore/releases/utils/pathnames';
import type {LoadableChartWidgetProps} from 'sentry/views/insights/common/components/widgets/types';

import {formatTooltipValue} from './formatters/formatTooltipValue';
import {formatXAxisTimestamp} from './formatters/formatXAxisTimestamp';
import {formatYAxisValue} from './formatters/formatYAxisValue';
import type {Anomalies} from './plottables/anomalies';
import {Area} from './plottables/area';
import {
  ContinuousTimeSeries,
  isLowConfidenceDataPoint,
} from './plottables/continuousTimeSeries';
import {HatchAreas, lowConfidenceAreaColors} from './plottables/hatchAreas';
import type {
  Plottable,
  PlottableTooltipContext,
  TooltipBaggage,
} from './plottables/plottable';
import {YAxisOffsets} from './plottables/yAxisOffsets';
import {assignPlottablesToYAxes} from './assignPlottablesToYAxes';
import {createReleaseSeriesOptions} from './createReleaseSeriesOptions';
import {createTimeSeriesWidgetYAxisOptions} from './createTimeSeriesWidgetYAxisOptions';
import {generateTimezoneAlignedTicks} from './generateTimezoneAlignedTicks';
import {FALLBACK_TYPE} from './settings';

export interface TimeSeriesWidgetVisualizationProps extends Partial<LoadableChartWidgetProps> {
  /**
   * An array of `Plottable` objects. This can be any object that implements the `Plottable` interface.
   */
  plottables: Plottable[];

  /**
   * How many releases, flag changes, and other annotations start in each chart
   * bucket, drawn as a band under the plot that marks each bucket with
   * annotations.
   */
  annotationCounts?: AnnotationCount[];

  /**
   * Seer anomaly detection results. Includes both the predicted band and anomalies.
   * The band is drawn as a shaded area, and anomalies are drawn as rectangular regions
   */
  anomalies?: Anomalies;

  /**
   * Sets the range of the Y axis.
   *
   * - `auto`: The Y axis starts at 0, and ends at the maximum value of the data.
   * - `dataMin`: The Y axis starts at a round tick value at or just below the minimum value of the data, and ends at the maximum value of the data.
   * Default: `auto`
   */
  axisRange?: AxisRange;

  /**
   * Reference to the chart instance
   */
  chartRef?: React.Ref<ReactEchartsRef>;
  /**
   * The props for the chart x range selection on drag.
   */
  chartXRangeSelection?: Partial<ChartXRangeSelectionProps>;

  /**
   * Cursor over the whole chart, in place of the pointer ECharts shows over
   * hoverable elements.
   */
  cursor?: CSS['cursor'];

  /**
   * Disables drag-to-zoom, so zooming never updates the URL or page filters.
   */
  disableZoom?: boolean;

  /**
   * Dropped-data annotations rendered as a severity band between the plot and
   * the x-axis line. The band is hidden when no bucket has enough dropped data to
   * highlight. `onClick` is called when the band is clicked.
   */
  droppedData?: DroppedDataProps;

  /**
   * Keeps the annotations band's space, as an empty track, until
   * `annotationCounts` arrive.
   */
  isAnnotationsLoading?: boolean;

  /**
   * Controls rendered at the end of the legend row. They render even when the legend is hidden.
   */
  legendActions?: React.ReactNode;

  /**
   * A mapping of time series field name to boolean. If the value is `false`, the series is hidden from view
   */
  legendSelection?: LegendSelection;

  /**
   * Called with a bucket's range when it's clicked in the annotations band or
   * on a pinned marker.
   */
  onAnnotationClick?: AnnotationClickHandler;

  /**
   * Callback that returns an updated `LegendSelection` after a user manipulations the selection via the legend
   */
  onLegendSelectionChange?: (selection: LegendSelection) => void;

  /**
   * Callback that returns an updated ECharts zoom selection. If omitted, the default behavior is to update the URL with updated `start` and `end` query parameters.
   */
  onZoom?: EChartDataZoomHandler;

  /**
   * Annotations that get a marker on the plot, at the bucket they start in.
   */
  pinnedAnnotations?: AnnotationItem[];

  ref?: React.Ref<ReactEchartsRef>;

  /**
   * Array of `Release` objects. If provided, they are plotted on line and area visualizations as vertical lines
   */
  releases?: Release[];

  /**
   * Returns extra HTML to append to the tooltip's series block.
   */
  renderTooltipSeriesDetails?: (seriesNames: string[], timestamp: number) => string;

  /**
   * Marks low-confidence buckets on the plot and in the tooltip.
   *
   * Default: `false`
   */
  showConfidence?: boolean;

  /**
   * Defines the legend's visibility.
   *
   * - `auto`: Show the legend if there are multiple series.
   * - `never`: Never show the legend.
   *
   * Default: `auto`
   */
  showLegend?: 'auto' | 'never' | 'always';

  /**
   * Defines the X axis visibility. Note that hiding the X axis also hides release bubbles.
   *
   * - `auto`: Show the X axis.
   * - `never`: Hide the X axis.
   *
   * Default: `auto`
   */
  showXAxis?: 'auto' | 'never';

  /**
   * Defines the Y axis visibility.
   *
   * - `auto`: Show the Y axis (or axes when multiple scales are used).
   * - `never`: Hide the Y axis while keeping axes in the option so series
   *   `yAxisIndex` references remain valid.
   *
   * Default: `auto`
   */
  showYAxis?: 'auto' | 'never';

  /**
   * Maximum number of series listed in the tooltip. When set, series are
   * listed from the highest value to the lowest with zero values last, and the
   * rest are summarized as "+X more".
   */
  tooltipLimit?: number;

  /**
   * Truncate the legend's "+n more" menu labels to the width the legend row
   * already caps its own at, instead of letting the menu size to its content.
   *
   * For charts in a box narrow enough to clip the menu. A Seer embed's card is
   * one, and the series names it charts are model-written, so the menu came out
   * wider than the card and was cut off (CW-2052). A full-width surface has the
   * room and should keep the untruncated names, which is the default.
   */
  truncateLegendMenuLabels?: boolean;

  /**
   * Smallest gap between Y axis ticks. Set it to 1 for counts, so ticks are
   * never fractional.
   */
  yAxisMinInterval?: number;
}

export function TimeSeriesWidgetVisualization(props: TimeSeriesWidgetVisualizationProps) {
  const {ref: forwardedRef, chartRef: externalChartRef} = props;
  if (!plottablesCanBeVisualized(props.plottables)) {
    throw new Error(NO_PLOTTABLE_VALUES);
  }

  // TODO: It would be polite to also scan for gaps (i.e., the items don't all
  // have the same difference in `timestamp`s) even though this is rare, since
  // the backend zerofills the data

  const chartRef = useRef<ReactEchartsRef | null>(null);
  const connectChartRef = useCallback((e: ReactEchartsRef | null) => {
    chartRef.current = e;
  }, []);
  const unregisterRef = useRef<(() => void) | null>(null);
  const {register: registerWithWidgetSyncContext, groupName} = useWidgetSyncContext();

  useEffect(() => {
    return () => {
      unregisterRef.current?.();
    };
  }, []);

  const pageFilters = usePageFilters();
  const {start, end, period, utc} =
    props.pageFilters?.datetime || pageFilters.selection.datetime;

  const theme = useResolvedTheme();
  const renderToString = useRenderToString();
  const navigate = useNavigate();
  const location = useLocation();
  const hasReleaseBubbles =
    props.showReleaseAs !== 'none' && props.showReleaseAs === 'bubble';

  // Local legend selection state used when the parent doesn't manage it
  const [localLegendSelection, setLocalLegendSelection] = useState<
    Record<string, boolean>
  >({});
  const legendSelection = props.legendSelection ?? localLegendSelection;
  const {onLegendSelectionChange} = props;
  const handleLegendSelectionChange = useCallback(
    (selection: Record<string, boolean>) => {
      setLocalLegendSelection(selection);
      onLegendSelectionChange?.(selection);
    },
    [onLegendSelectionChange]
  );

  const {
    onDataZoom,
    onChartReady: onChartReadyZoom,
    ...chartZoomProps
  } = useChartZoom({disabled: props.disableZoom, saveOnZoom: true});

  const {brush, onBrushEnd, onBrushStart, toolBox, ActionMenu} = useChartXRangeSelection({
    chartRef,
    deps: [props.plottables],
    disabled: true,
    chartsGroupName: groupName,
    ...props.chartXRangeSelection,
  });

  // Partition plottables across left/right Y axes by data type. Shared with
  // the Slack dashboards-widget unfurl chart so unfurls render multi-aggregate
  // widgets (e.g. `count` + `avg(duration)`) the same way the UI does.
  const {leftYAxisType, rightYAxisType, unitForType, getYAxisPosition} =
    assignPlottablesToYAxes(props.plottables);

  const axisRangeProp = getAxisRange(props.axisRange) ?? 'auto';

  const leftYAxis = createTimeSeriesWidgetYAxisOptions(
    {
      axisLabel: {
        hideOverlap: true,
        formatter: (value: number) =>
          formatYAxisValue(value, leftYAxisType, unitForType[leftYAxisType] ?? undefined),
      },
      position: 'left',
      minInterval: props.yAxisMinInterval,
    },
    leftYAxisType,
    axisRangeProp
  );

  const rightYAxis = rightYAxisType
    ? createTimeSeriesWidgetYAxisOptions(
        {
          axisLabel: {
            hideOverlap: true,
            formatter: (value: number) =>
              formatYAxisValue(
                value,
                rightYAxisType,
                unitForType[rightYAxisType] ?? undefined
              ),
          },
          position: 'right',
          minInterval: props.yAxisMinInterval,
        },
        rightYAxisType,
        axisRangeProp
      )
    : undefined;

  // Set up a fallback palette for any plottable without a color
  const paletteSize = props.plottables.filter(plottable => plottable.needsColor).length;

  const palette = useMemo(
    () => (paletteSize > 0 ? theme.chart.getColorPalette(paletteSize - 1) : []),
    [paletteSize, theme.chart]
  );

  const formatValueOfType: PlottableTooltipContext['formatValue'] = (value, type) =>
    formatTooltipValue(value, type, unitForType[type] ?? undefined);

  const getTooltipContext = (timestamp: number): PlottableTooltipContext => ({
    baggage: mergeTooltipBaggage(
      plottables.map(plottable => plottable.getBaggage?.(timestamp) ?? {})
    ),
    formatValue: formatValueOfType,
    showConfidence: props.showConfidence ?? false,
    timestamp,
    utc: utc ?? false,
  });

  const renderExtraTooltipContent = (timestamp: number): string => {
    const context = getTooltipContext(timestamp);
    const sections = plottables.flatMap(plottable => {
      const content = plottable.extraTooltipContent?.(context);
      return defined(content) ? [{name: plottable.name, content}] : [];
    });
    if (sections.length === 0) {
      return '';
    }

    // Each section is laid out by the tooltip's `.tooltip-series > div` rule,
    // the same as the series rows above it
    return renderToString(
      <Fragment>
        {sections.map(({name, content}) => (
          <Stack key={name} gap="md" paddingTop="md" width="100%">
            <Separator orientation="horizontal" borderColor="secondary" />
            {content}
          </Stack>
        ))}
      </Fragment>
    );
  };

  // Create tooltip formatter
  const formatTooltip: TooltipFormatterCallback<TopLevelFormatterParams> = (
    params,
    asyncTicket
  ) => {
    // Only show the tooltip of the current chart. Otherwise, all tooltips
    // in the chart group appear.
    if (!isChartHovered(chartRef?.current)) {
      return '';
    }

    // Each param's row, rendered by the plottable that owns its series.
    // Params are matched to plottables by series name, not `seriesIndex`:
    // when the series change, ECharts keeps series that have an `id` (like the
    // anomaly series) at their old index, so the index can point at a
    // different series than ours
    const rows = new Map<CallbackDataParams, string>();
    // We split each series into a complete and incomplete series, and they
    // have the same name. The two series overlap at one point on the chart, to
    // create a continuous line. This prevents both from showing up
    const uniqueSeries = new Set<string>();

    for (const param of toArray(params)) {
      // When a chart re-renders while its tooltip is open, ECharts replays the
      // pre-render data indices against the new data. A shrunk series leaves
      // the index past the end, so the param has no data tuple to read
      if (!Array.isArray(param.value)) {
        continue;
      }

      const [timestamp, value] = param.value;
      const seriesName = param.seriesName ?? '';
      if (
        value === null ||
        typeof timestamp !== 'number' ||
        uniqueSeries.has(seriesName)
      ) {
        continue;
      }

      const plottable = plottablesBySeriesName.get(seriesName);
      const row = plottable?.tooltipLine?.(param, getTooltipContext(timestamp));
      if (row === null || row === undefined) {
        continue;
      }

      uniqueSeries.add(seriesName);
      rows.set(param, renderToString(row));
    }

    // Rows of the passed plottables go through the shared formatter, which
    // sorts and limits them. Rows the chart adds itself, like the anomaly
    // threshold, go below them in a stable order
    const isPassedPlottableRow = (param: CallbackDataParams) =>
      props.plottables.some(
        plottable => plottable === plottablesBySeriesName.get(param.seriesName ?? '')
      );
    const rowParams = [...rows.keys()].filter(isPassedPlottableRow);
    const addedRows = [...rows]
      .filter(([param]) => !isPassedPlottableRow(param))
      .map(([, row]) => row)
      .join('');

    // `getFormatter` reads the tooltip timestamp off the first series, so hand
    // it an empty list and it throws
    if (rowParams.length === 0) {
      return '';
    }

    return getFormatter({
      isGroupedByDate: true,
      showTimeInTooltip: true,
      renderSeriesRow: serie => rows.get(serie),
      renderHeader: seriesParams =>
        props.showConfidence &&
        seriesParams.some(param => isLowConfidenceDataPoint(param.data))
          ? renderToString(
              <Flex
                className="tooltip-header"
                align="center"
                gap="sm"
                background="secondary"
                borderBottomColor="secondary"
                padding="md xl"
              >
                <IconWarning size="xs" variant="muted" aria-hidden />
                <Text size="sm" variant="muted">
                  {t('Low confidence')}
                </Text>
              </Flex>
            )
          : '',
      // Plottables' extra content, like anomalies, goes last
      renderSeriesDetails: (seriesNames, timestamp) =>
        addedRows +
        (props.renderTooltipSeriesDetails?.(seriesNames, timestamp) ?? '') +
        renderExtraTooltipContent(timestamp),
      limit: props.tooltipLimit,
      truncate: false,
      utc: utc ?? false,
    })(rowParams, asyncTicket);
  };

  const yAxes: YAXisComponentOption[] = [leftYAxis, rightYAxis].filter(axis => !!axis);

  // find min/max timestamp of *all* timeSeries. Drop null boundaries from
  // non-time-bounded plottables (e.g. `Thresholds`) so they cannot become
  // `latestTimeStamp`, leaving release bubbles with no `maxTime` to bucket.
  // Find the bounds in one pass rather than sorting all boundaries.
  const [earliestTimeStamp, latestTimeStamp] = useMemo(() => {
    let earliest: number | undefined;
    let latest: number | undefined;
    for (const plottable of props.plottables) {
      for (const timestamp of [plottable.start, plottable.end]) {
        if (defined(timestamp)) {
          earliest = earliest === undefined ? timestamp : Math.min(earliest, timestamp);
          latest = latest === undefined ? timestamp : Math.max(latest, timestamp);
        }
      }
    }
    return [earliest, latest] as const;
  }, [props.plottables]);
  const bubbleReleases = useMemo(
    () =>
      hasReleaseBubbles
        ? props.releases?.map(({timestamp, version}) => ({date: timestamp, version}))
        : [],
    [hasReleaseBubbles, props.releases]
  );

  const {
    connectReleaseBubbleChartRef,
    releaseBubbleSeries,
    releaseBubbleXAxis,
    releaseBubbleGrid,
    releaseBubbleYAxis,
  } = useReleaseBubbles({
    chartId: props.id,
    minTime: earliestTimeStamp,
    maxTime: latestTimeStamp,
    releases: bubbleReleases,
    legendSelected: true,
    yAxisIndex: yAxes.length,
  });

  if (releaseBubbleYAxis) {
    yAxes.push(releaseBubbleYAxis);
  }

  // `useReleaseBubbles` returns an empty object when there are no bubbles to draw.
  const releaseBubblesHeight =
    'offset' in releaseBubbleXAxis ? releaseBubbleXAxis.offset : 0;
  const releaseGridBottom = 'bottom' in releaseBubbleGrid ? releaseBubbleGrid.bottom : 0;

  const hasAnnotations =
    props.isAnnotationsLoading ||
    (props.annotationCounts?.length ?? 0) > 0 ||
    (props.pinnedAnnotations?.length ?? 0) > 0;
  const bandBuckets = useMemo(
    () => (hasAnnotations ? getBandBuckets(props.plottables) : []),
    [hasAnnotations, props.plottables]
  );
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const barsPerAnnotationBucket = useBarsPerAnnotationBucket(
    chartContainerRef,
    bandBuckets.length
  );
  const annotationBand = useAnnotationBand({
    buckets: bandBuckets,
    barsPerBucket: barsPerAnnotationBucket,
    counts: props.annotationCounts,
    isLoading: props.isAnnotationsLoading,
    onClick: props.onAnnotationClick,
  });
  const annotationMarkers = useAnnotationMarkers({
    buckets: bandBuckets,
    chartRef,
    items: props.pinnedAnnotations,
    onClick: props.onAnnotationClick,
    utc,
  });
  const annotationMarkerSeries = annotationMarkers
    ? {...annotationMarkers.series, yAxisIndex: yAxes.length}
    : null;
  if (annotationMarkerSeries) {
    yAxes.push(BAND_Y_AXIS);
  }

  const droppedDataBand = useDroppedDataBand({droppedData: props.droppedData});
  const bands = useBandTooltips([droppedDataBand, annotationBand], {chartRef, utc});

  const showYAxisProp = props.showYAxis ?? 'auto';
  const showYAxis = showYAxisProp === 'auto';

  const releaseSeries =
    props.releases && props.showReleaseAs !== 'none'
      ? hasReleaseBubbles
        ? releaseBubbleSeries
        : createReleaseSeriesOptions(
            theme,
            props.releases,
            function onReleaseClick(release: Release) {
              navigate(
                makeReleaseDrawerPathname({
                  query: location.query,
                  release: release.version,
                  source: 'time-series-widget',
                })
              );
            },
            utc ?? false
          )
      : null;

  const handleChartRef = useCallback(
    (e: ReactEchartsRef | null) => {
      connectReleaseBubbleChartRef(e);
      if (!e?.getEchartsInstance) {
        return;
      }

      for (const plottable of props.plottables) {
        plottable.handleChartRef?.(e);
      }
    },
    [connectReleaseBubbleChartRef, props.plottables]
  );

  const mergedChartRef = useMemo(
    () => mergeRefs(forwardedRef, externalChartRef, connectChartRef, handleChartRef),
    [forwardedRef, externalChartRef, connectChartRef, handleChartRef]
  );

  const handleLegendSelectChanged = useCallback<EChartLegendSelectChangeHandler>(
    event => {
      handleLegendSelectionChange(event.selected);
    },
    [handleLegendSelectionChange]
  );

  const {cursor} = props;
  const handleChartReady = useCallback(
    (instance: ECharts) => {
      onChartReadyZoom(instance);
      unregisterRef.current?.();
      unregisterRef.current = registerWithWidgetSyncContext(instance);
      if (cursor) {
        const zr = instance.getZr();
        zr.on('mousemove', () => zr.setCursorStyle(cursor));
      }
    },
    [onChartReadyZoom, registerWithWidgetSyncContext, cursor]
  );

  const showXAxisProp = props.showXAxis ?? 'auto';
  const showXAxis = showXAxisProp === 'auto';

  const timezone = utc ? 'UTC' : getUserTimezone();
  const customTicks = useMemo(() => {
    if (earliestTimeStamp === undefined || latestTimeStamp === undefined) {
      return;
    }
    return generateTimezoneAlignedTicks(
      earliestTimeStamp,
      latestTimeStamp,
      X_AXIS_SPLIT_NUMBER,
      timezone
    );
  }, [earliestTimeStamp, latestTimeStamp, timezone]);

  const hasCustomTicks = customTicks && customTicks.length > 0;

  const xAxis = showXAxis
    ? {
        animation: false,
        type: 'value' as const,
        min: 'dataMin' as const,
        max: 'dataMax' as const,
        axisLabel: {
          padding: [0, 10, 0, 10],
          formatter: (value: number) => {
            return formatXAxisTimestamp(value, timezone);
          },
          ...(hasCustomTicks
            ? // With `customValues`, `showMinLabel`/`showMaxLabel` govern the
              // first and last custom tick. ECharts auto-hides them when it
              // thinks they'd clip at the axis edge, so force both on.
              {customValues: customTicks, showMinLabel: true, showMaxLabel: true}
            : {}),
        },
        axisTick: {show: true, ...(hasCustomTicks ? {customValues: customTicks} : {})},
        // When customValues are provided, suppress auto-tick generation
        // so ECharts only renders our timezone-aligned ticks.
        splitNumber: hasCustomTicks ? 0 : X_AXIS_SPLIT_NUMBER,
        axisLine: {onZero: releaseBubblesHeight === 0},
        offset: releaseBubblesHeight,
      }
    : HIDDEN_AXIS;

  // Hiding the X axis removes all chart elements under the X axis line. This
  // will cut off the bottom of the lowest Y axis label. To create space for
  // that label, add some grid padding.
  const xAxisGrid = showXAxis ? {} : {bottom: 5};

  // Release bubbles are toggled from outside the chart (e.g., a dashboard
  // widget's Layers menu), so only release lines get a legend item.
  const releaseLegendSeries = hasReleaseBubbles ? null : releaseSeries;

  let visibleSeriesCount = props.plottables.length;
  if (releaseLegendSeries) {
    visibleSeriesCount += 1;
  }

  const showLegendProp = props.showLegend ?? 'auto';
  const showLegend =
    (showLegendProp !== 'never' && visibleSeriesCount > 1) || showLegendProp === 'always';
  const isShownInLegend = (plottable: Plottable) =>
    !showLegend || legendSelection[plottable.name] !== false;

  const thresholdMaxOffset = 10;

  const lowConfidenceAreas = props.showConfidence
    ? new HatchAreas(
        mergeTimeRanges(
          props.plottables
            // Series hidden from the legend don't mark their low confidence data
            .filter(isShownInLegend)
            .flatMap(plottable =>
              plottable instanceof ContinuousTimeSeries
                ? plottable.lowConfidenceRanges
                : []
            )
        ),
        {
          name: LOW_CONFIDENCE_AREAS_NAME,
          ...lowConfidenceAreaColors(theme),
          // The first plottable's type always gets the left axis
          dataType: props.plottables[0]?.dataType ?? FALLBACK_TYPE,
        }
      )
    : null;

  // Plottables the chart creates itself go last, so they stay out of the
  // legend and the Y axis assignment, which only read `props.plottables`
  const plottables: Plottable[] = [
    ...props.plottables,
    ...(props.anomalies && !props.anomalies.isEmpty ? [props.anomalies] : []),
    ...(lowConfidenceAreas && !lowConfidenceAreas.isEmpty ? [lowConfidenceAreas] : []),
  ];

  // Keep track of which `Series[]` indexes correspond to which `Plottable` so
  // we can look up the types in the tooltip. We need this so we can find the
  // plottable responsible for a given value in the tooltip formatter. The only
  // tool ECharts gives us is the `seriesIndex` properly. Any given `Plottable`
  // can be mapped to 1 or more `Series`, so we need to maintain a reverse
  // lookup
  let seriesIndex = 0;
  const plottablesBySeriesName = new Map<string, Plottable>();
  const seriesIndexToPlottableMapRanges: Array<Range<Plottable>> = [];

  const dataBounds =
    defined(earliestTimeStamp) && defined(latestTimeStamp)
      ? {start: earliestTimeStamp, end: latestTimeStamp}
      : undefined;

  // Keeping track of the area series stacking manually. We need this for painting
  // custom area series for hatching. Each custom series needs to be "offset" upward
  // to account for stacking, and this is how we keep track of that offset.
  const yAxisOffsets: Record<'left' | 'right', YAxisOffsets> = {
    left: new YAxisOffsets(),
    right: new YAxisOffsets(),
  };

  // Keep track of what color in the chosen palette we're assigning
  let seriesColorIndex = 0;
  const seriesFromPlottables: SeriesOption[] = [];
  for (const plottable of plottables) {
    let color: string | undefined;

    if (plottable.needsColor) {
      // For any timeseries in need of a color, pull from the chart palette
      color = palette[seriesColorIndex % palette.length]!; // Mod the index in case the number of plottables exceeds the palette length
      seriesColorIndex += 1;
    }

    const yAxisPosition = getYAxisPosition(plottable);
    const unit = unitForType[plottable.dataType ?? FALLBACK_TYPE];
    const areaYAxisOffsets =
      props.showConfidence && plottable instanceof Area
        ? yAxisOffsets[yAxisPosition]
        : undefined;

    // TODO: Type checking would be welcome here, but `plottingOptions` is unknown, since it depends on the implementation of the `Plottable` interface
    const seriesOfPlottable = plottable.toSeries({
      color,
      yAxisPosition,
      unit,
      theme,
      maxOffset: thresholdMaxOffset,
      bounds: dataBounds,
      lowConfidenceStripes: props.showConfidence,
      yAxisOffsets: areaYAxisOffsets,
    });

    // Raise the next area on this Y axis to the top of this one. An area hidden
    // from the legend isn't drawn, so ECharts doesn't stack it, and it doesn't
    // raise the areas after it
    if (plottable instanceof Area && areaYAxisOffsets && isShownInLegend(plottable)) {
      yAxisOffsets[yAxisPosition] = plottable.addToYAxisOffsets(
        areaYAxisOffsets,
        unit ?? null
      );
    }

    seriesIndexToPlottableMapRanges.push({
      min: seriesIndex,
      max: seriesIndex + seriesOfPlottable.length,
      value: plottable,
    });
    seriesIndex += seriesOfPlottable.length;

    seriesFromPlottables.push(...seriesOfPlottable);
    for (const serie of seriesOfPlottable) {
      if (typeof serie.name === 'string' && !plottablesBySeriesName.has(serie.name)) {
        plottablesBySeriesName.set(serie.name, plottable);
      }
    }
  }

  const seriesIndexToPlottableRangeMap = new RangeMap<Plottable>(
    seriesIndexToPlottableMapRanges
  );

  // Build legend items by extracting colors from the generated ECharts
  // series. This is the single source of truth for color — we avoid
  // re-deriving palette assignments so legend swatches can never diverge
  // from the actual chart series. Some plottables (e.g. Samples) use a
  // callback function for itemStyle.color; in that case we fall back to
  // a neutral theme color for the legend swatch.
  const chartLegendItems: LegendItem[] = props.plottables.map(plottable => {
    const series = seriesFromPlottables.find(s => s.name === plottable.name);
    const seriesColor =
      (series as {color?: unknown})?.color ??
      (series as {itemStyle?: {color?: unknown}})?.itemStyle?.color;
    const color = typeof seriesColor === 'string' ? seriesColor : theme.colors.gray300;
    return {
      name: plottable.name,
      label: plottable.label,
      suffix: plottable.labelSuffix,
      color,
    };
  });

  if (releaseLegendSeries) {
    const releaseName =
      typeof releaseLegendSeries.name === 'string' ? releaseLegendSeries.name : '';
    const releaseColor =
      typeof releaseLegendSeries.color === 'string' ? releaseLegendSeries.color : '';
    chartLegendItems.push({name: releaseName, label: releaseName, color: releaseColor});
  }

  // ECharts needs every known legend item to be present in the selection state.
  // This ensures that when the legend is clicked, none of the series are permanently hidden.
  const normalizedLegendSelection = chartLegendItems.reduce<Record<string, boolean>>(
    (acc, item) => {
      acc[item.name] = !showLegend || legendSelection[item.name] !== false;
      return acc;
    },
    {}
  );

  const allSeries = [
    ...seriesFromPlottables,
    releaseSeries,
    annotationMarkerSeries,
  ].filter(defined);

  const runHandler = (
    batch: {dataIndex: number; seriesIndex?: number},
    handlerName: 'onClick' | 'onHighlight' | 'onDownplay'
  ): void => {
    if (batch.seriesIndex === undefined) {
      return;
    }

    const affectedRange = seriesIndexToPlottableRangeMap.getRange(batch.seriesIndex);
    const affectedPlottable = affectedRange?.value;

    if (
      !defined(affectedRange) ||
      !defined(affectedPlottable) ||
      !defined(affectedPlottable[handlerName])
    ) {
      return;
    }

    affectedPlottable[handlerName](
      getPlottableEventDataIndex(allSeries, batch, affectedRange)
    );
  };

  const handleClick: EChartClickHandler = event => {
    if (annotationMarkers && event.seriesId === annotationMarkers.series.id) {
      annotationMarkers.onClick(event.dataIndex);
      return;
    }
    runHandler(event, 'onClick');
  };

  const handleHighlight: EChartHighlightHandler = event => {
    // Unlike click events, highlights happen to potentially more than one
    // series at a time. We have to iterate each item in the batch
    for (const batch of event.batch ?? []) {
      runHandler(batch, 'onHighlight');
    }
  };

  const handleDownplay: EChartDownplayHandler = event => {
    // Unlike click events, downplays happen to potentially more than one
    // series at a time. We have to iterate each item in the batch
    for (const batch of event.batch ?? []) {
      // Downplay events sometimes trigger for the entire series, rather than
      // for individual points. We are ignoring these. It's not clear why or
      // when they are called, but they appear to be redundant.
      if (defined(batch.dataIndex) && defined(batch.seriesIndex)) {
        runHandler(batch, 'onDownplay');
      }
    }
  };

  const band = mergeChartBands(
    {
      grid: {
        // NOTE: Adding a few pixels of left padding prevents ECharts from
        // incorrectly truncating long labels. See
        // https://github.com/apache/echarts/issues/15562
        left: 2,
        top: 10,
        right: 8,
        bottom: releaseGridBottom,
        containLabel: true,
      },
      xAxis,
      yAxes,
      series: allSeries,
      onClick: handleClick,
    },
    bands,
    {offset: releaseBubblesHeight}
  );

  const legend = showLegend ? (
    <ChartLegend
      items={chartLegendItems}
      selected={normalizedLegendSelection}
      onSelectionChange={handleLegendSelectionChange}
      truncateMenuLabels={props.truncateLegendMenuLabels}
    />
  ) : null;

  return (
    <Stack height="100%">
      {ActionMenu}
      {props.legendActions ? (
        <Flex align="center" gap="sm">
          <Container flex="1" minWidth="0">
            {legend}
          </Container>
          {props.legendActions}
        </Flex>
      ) : (
        legend
      )}
      <Container ref={chartContainerRef} flex="1 1 0%" minHeight="0">
        <BaseChart
          ref={mergedChartRef}
          autoHeightResize
          renderer="canvas"
          series={band.series}
          grid={{...band.grid, ...xAxisGrid}}
          legend={{show: false, selected: normalizedLegendSelection}}
          onLegendSelectChanged={handleLegendSelectChanged}
          tooltip={{
            appendToBody: true,
            trigger: 'axis',
            axisPointer: {type: 'cross'},
            formatter: formatTooltip,
          }}
          xAxis={band.xAxis}
          yAxes={showYAxis ? band.yAxes : band.yAxes.map(() => HIDDEN_AXIS)}
          {...chartZoomProps}
          onDataZoom={props.onZoom ?? onDataZoom}
          toolBox={toolBox ?? chartZoomProps.toolBox}
          brush={brush}
          onBrushStart={onBrushStart}
          onBrushEnd={onBrushEnd}
          onChartReady={handleChartReady}
          isGroupedByDate
          useMultilineDate
          start={start ? new Date(start) : undefined}
          end={end ? new Date(end) : undefined}
          period={period}
          utc={utc ?? undefined}
          onHighlight={handleHighlight}
          onDownplay={handleDownplay}
          onClick={band.onClick}
        />
      </Container>
    </Stack>
  );
}

/**
 * Each plottable creates anywhere from 1 to N `Series` objects. When an event fires on a `Series` object, ECharts reports a `dataIndex`. This index won't match the data inside inside the original `Plottable`, since it produced more than on `Series`. To map backwards, we need to calculate an offset, based on how many other `Series` this plottable produced.
 *
 * e.g., If this is the third series of the plottable, the data index in the plottable needs to be offset by the data counts of the first two.
 *
 * @param series All series plotted on the chart
 * @param affectedRange The range of series that the plottable is responsible for
 * @param seriesIndex The index of the series where the event fires
 * @returns The offset, as a number, of how many points the previous series are responsible for
 */
function getPlottableEventDataIndex(
  series: SeriesOption[],
  event: {dataIndex: number; seriesIndex?: number},
  affectedRange: Range<Plottable>
): number {
  const {dataIndex, seriesIndex} = event;

  const dataIndexOffset = series
    .slice(affectedRange.min ?? 0, seriesIndex)
    .reduce(
      (total, seriesOfPlottable) =>
        total +
        (Array.isArray(seriesOfPlottable.data) ? seriesOfPlottable.data.length : 0),
      0
    );

  return dataIndexOffset + dataIndex;
}

function getBandBuckets(plottables: Plottable[]): BandBucket[] {
  const plottable = plottables.find(item => item instanceof ContinuousTimeSeries);
  if (!plottable) {
    return [];
  }

  const {meta, values} = plottable.timeSeries;
  return values
    .map(({timestamp}) => ({start: timestamp, end: timestamp + meta.interval}))
    .toSorted((a, b) => a.start - b.start);
}

export const LOW_CONFIDENCE_AREAS_NAME = '__low_confidence__';

// Hide every part of the axis so ECharts will remove those elements and also
const X_AXIS_SPLIT_NUMBER = 10;

// remove the visual space they would take up if they were there.
const HIDDEN_AXIS = {
  show: false,
  splitLine: {show: false},
  axisLine: {show: false},
  axisTick: {show: false},
  axisLabel: {show: false},
  axisPointer: {label: {show: false}},
} satisfies XAXisComponentOption | YAXisComponentOption;

TimeSeriesWidgetVisualization.LoadingPlaceholder = WidgetLoadingPanel;
TimeSeriesWidgetVisualization.NoData = WidgetNoDataPanel;

/**
 * Combines every plottable's baggage. Each kind of baggage is keyed by plottable
 * name, so plottables add to it without overwriting each other.
 */
function mergeTooltipBaggage(baggages: TooltipBaggage[]): TooltipBaggage {
  return baggages.reduce<TooltipBaggage>(
    (merged, baggage) => ({thresholds: {...merged.thresholds, ...baggage.thresholds}}),
    {}
  );
}
