import {useCallback, useMemo} from 'react';
import {mergeRefs} from '@react-aria/utils';

import {useResolvedTheme} from '@sentry/scraps/theme';

import {BarChart, type BarChartSeries} from 'sentry/components/charts/barChart';
import {legend} from 'sentry/components/charts/components/legend';
import {defaultFormatAxisLabel} from 'sentry/components/charts/components/tooltip';
import {useChartZoom} from 'sentry/components/charts/useChartZoom';
import {useFlagSeries} from 'sentry/components/featureFlags/hooks/useFlagSeries';
import type {RawFlag} from 'sentry/components/featureFlags/utils';
import {t} from 'sentry/locale';
import type {
  EChartLegendSelectChangeHandler,
  EChartRenderedHandler,
  ReactEchartsRef,
} from 'sentry/types/echarts';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {ReleaseMetaBasic} from 'sentry/types/release';
import type {EventView} from 'sentry/utils/discover/eventView';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {
  RELEASE_BUBBLE_SERIES_NAME,
  useReleaseBubbles,
} from 'sentry/views/explore/releases/releaseBubbles/useReleaseBubbles';
import {makeReleaseDrawerPathname} from 'sentry/views/explore/releases/utils/pathnames';

import {useCurrentEventMarklineSeries} from './hooks/useEventMarkLineSeries';
import {useReleaseMarkLineSeries} from './hooks/useReleaseMarkLineSeries';
import {EVENT_GRAPH_WIDGET_ID} from './constants';
import {EVENT_GRAPH_HEIGHT} from './eventGraphPreview';
import {Tab} from './types';
import {useGroupDetailsRoute} from './useGroupDetailsRoute';

export interface EventGraphSeriesPoint {
  name: number;
  value: number;
}

export type EventGraphLegendSelected = {'Feature Flags': boolean; Releases: boolean};

interface EventGraphChartProps {
  disableZoomNavigation: boolean;
  event: Event | undefined;
  eventSeries: EventGraphSeriesPoint[];
  eventView: EventView;
  flags: RawFlag[];
  group: Group;
  isUnfilteredStatsEnabled: boolean;
  legendSelected: EventGraphLegendSelected;
  onLegendSelectedChange: (name: string, selected: boolean) => void;
  onRendered: EChartRenderedHandler;
  releases: ReleaseMetaBasic[];
  showReleasesAs: 'line' | 'bubble';
  unfilteredEventSeries: EventGraphSeriesPoint[];
  unfilteredUserSeries: EventGraphSeriesPoint[];
  userSeries: EventGraphSeriesPoint[];
  visibleSeries: 'event' | 'user';
  ref?: React.Ref<ReactEchartsRef>;
}

/**
 * The interactive chart of the issue details event graph. `EventGraph` only
 * downloads this, and echarts with it, once someone interacts with the graph.
 */
export function EventGraphChart({
  disableZoomNavigation,
  event,
  eventSeries,
  eventView,
  flags,
  group,
  isUnfilteredStatsEnabled,
  legendSelected,
  onLegendSelectedChange,
  onRendered,
  releases,
  showReleasesAs,
  unfilteredEventSeries,
  unfilteredUserSeries,
  userSeries,
  visibleSeries,
  ref,
}: EventGraphChartProps) {
  const theme = useResolvedTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const {currentTab} = useGroupDetailsRoute();
  const shouldShowBubbles = showReleasesAs !== 'line';

  const chartZoomProps = useChartZoom({
    disabled: disableZoomNavigation,
    saveOnZoom: true,
  });

  const currentEventSeries = useCurrentEventMarklineSeries({
    event,
    group,
    eventSeries,
    isFiltered: isUnfilteredStatsEnabled,
    unfilteredEventSeries,
    seriesType: visibleSeries,
  });

  const handleReleaseLineClick = useCallback(
    (release: ReleaseMetaBasic) => {
      navigate(
        makeReleaseDrawerPathname({
          location,
          release: release.version,
          source: 'issue-details',
        })
      );
    },
    [location, navigate]
  );

  const releaseSeries = useReleaseMarkLineSeries({
    group,
    releases: shouldShowBubbles ? [] : releases,
    onReleaseClick: handleReleaseLineClick,
  });

  // always show flag lines regardless of release line/bubble display
  const flagSeries = useFlagSeries({event, flags});

  // Read the bucket size off the bars on screen, which are still the previous
  // interval's while a resize refetches. Release buckets and tooltips both
  // line up to it.
  const [firstBar, secondBar] = eventSeries;
  const lastBar = eventSeries.at(-1);
  const bucketSize = firstBar && secondBar ? secondBar.name - firstBar.name : undefined;

  const {
    connectReleaseBubbleChartRef,
    onReleaseBubbleLegendSelectChanged,
    releaseBubbleSeries,
    releaseBubbleXAxis,
    releaseBubbleGrid,
  } = useReleaseBubbles({
    chartId: EVENT_GRAPH_WIDGET_ID,
    eventId: event?.id,
    alignInMiddle: true,
    legendSelected: legendSelected.Releases,
    desiredBuckets: eventSeries.length,
    minTime: firstBar?.name,
    maxTime: lastBar && bucketSize ? lastBar.name + bucketSize : undefined,
    releases: shouldShowBubbles ? releases : [],
    flags: shouldShowBubbles ? flags : [],
    projects: eventView.project,
    environments: eventView.environment,
    datetime: {start: eventView.start, end: eventView.end, period: eventView.statsPeriod},
  });

  const mergedChartRef = useMemo(
    () => mergeRefs(ref, connectReleaseBubbleChartRef),
    [ref, connectReleaseBubbleChartRef]
  );

  const series = useMemo((): BarChartSeries[] => {
    const seriesData: BarChartSeries[] = [];

    if (visibleSeries === 'user') {
      if (isUnfilteredStatsEnabled) {
        seriesData.push({
          seriesName: t('Total users'),
          itemStyle: {
            borderRadius: [2, 2, 0, 0],
            borderColor: theme.tokens.border.transparent.neutral.muted,
            color: theme.tokens.dataviz.semantic.other,
          },
          barGap: '-100%', // Makes bars overlap completely
          data: unfilteredUserSeries,
          animation: false,
        });
      }

      seriesData.push({
        seriesName: isUnfilteredStatsEnabled ? t('Matching users') : t('Users'),
        itemStyle: {
          borderRadius: [2, 2, 0, 0],
          borderColor: theme.tokens.border.transparent.neutral.muted,
          color: isUnfilteredStatsEnabled
            ? theme.tokens.dataviz.semantic.accent
            : theme.tokens.dataviz.semantic.other,
        },
        data: userSeries,
        animation: false,
      });
    }
    if (visibleSeries === 'event') {
      if (isUnfilteredStatsEnabled) {
        seriesData.push({
          seriesName: t('Total events'),
          itemStyle: {
            borderRadius: [2, 2, 0, 0],
            borderColor: theme.tokens.border.transparent.neutral.muted,
            color: theme.tokens.dataviz.semantic.other,
          },
          barGap: '-100%', // Makes bars overlap completely
          data: unfilteredEventSeries,
          animation: false,
        });
      }

      seriesData.push({
        seriesName: isUnfilteredStatsEnabled ? t('Matching events') : t('Events'),
        itemStyle: {
          borderRadius: [2, 2, 0, 0],
          borderColor: theme.tokens.border.transparent.neutral.muted,
          color: isUnfilteredStatsEnabled
            ? theme.tokens.dataviz.semantic.accent
            : theme.tokens.dataviz.semantic.other,
        },
        data: eventSeries,
        animation: false,
      });
    }

    // Only display the current event mark line if on the issue details tab
    if (currentEventSeries?.markLine && currentTab === Tab.DETAILS) {
      seriesData.push(currentEventSeries as BarChartSeries);
    }

    if (releaseSeries?.markLine) {
      seriesData.push(releaseSeries as BarChartSeries);
    }

    if (flagSeries.markLine && flagSeries.type === 'line') {
      seriesData.push(flagSeries as BarChartSeries);
    }

    return seriesData;
  }, [
    visibleSeries,
    userSeries,
    eventSeries,
    currentEventSeries,
    releaseSeries,
    flagSeries,
    theme,
    isUnfilteredStatsEnabled,
    unfilteredEventSeries,
    unfilteredUserSeries,
    currentTab,
  ]);

  const legendConfig = legend({
    theme,
    orient: 'horizontal',
    align: 'left',
    show: true,
    top: 4,
    right: 8,
    data: flagSeries.type === 'line' ? ['Feature Flags', 'Releases'] : ['Releases'],
    selected: legendSelected,
    zlevel: 10,
    inactiveColor: theme.tokens.content.secondary,
    formatter: name => (name === RELEASE_BUBBLE_SERIES_NAME ? t('Releases') : name),
  });

  const onLegendSelectChanged = useCallback<EChartLegendSelectChangeHandler>(
    (params, instance) => {
      onReleaseBubbleLegendSelectChanged(params, instance);
      onLegendSelectedChange(params.name, Boolean(params.selected[params.name]));
    },
    [onReleaseBubbleLegendSelectChanged, onLegendSelectedChange]
  );

  return (
    <BarChart
      ref={mergedChartRef}
      height={EVENT_GRAPH_HEIGHT}
      series={series}
      additionalSeries={releaseBubbleSeries ? [releaseBubbleSeries] : []}
      legend={legendConfig}
      onLegendSelectChanged={onLegendSelectChanged}
      onRendered={onRendered}
      showTimeInTooltip
      utc={location.query.utc === 'true'}
      grid={{left: 8, right: 8, top: 20, bottom: 0, ...releaseBubbleGrid}}
      tooltip={{
        appendToBody: true,
        formatAxisLabel: (
          value,
          isTimestamp,
          utc,
          showTimeInTooltip,
          addSecondsToTimeFormat,
          _bucketSize,
          _seriesParamsOrParam
        ) =>
          String(
            defaultFormatAxisLabel(
              value,
              isTimestamp,
              utc,
              showTimeInTooltip,
              addSecondsToTimeFormat,
              bucketSize
            )
          ),
      }}
      yAxis={{
        splitNumber: 2,
        minInterval: 1,
        axisLabel: {
          formatter: (value: number) => {
            return formatAbbreviatedNumber(value);
          },
        },
      }}
      xAxis={{axisTick: {show: false}, axisLabel: {margin: 8}, ...releaseBubbleXAxis}}
      {...chartZoomProps}
    />
  );
}
