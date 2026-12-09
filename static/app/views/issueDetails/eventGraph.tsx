import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from 'react';
import styled from '@emotion/styled';
import {mergeProps} from '@react-aria/utils';
import {useDebouncedCallback} from '@tanstack/react-pacer';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button, type ButtonProps} from '@sentry/scraps/button';
import {Container, Grid, type FlexProps, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {getLoadedEcharts, loadEchartsCore} from 'sentry/components/charts/echartsRuntime';
import {useFlagsInEvent} from 'sentry/components/featureFlags/hooks/useFlagsInEvent';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct, tn} from 'sentry/locale';
import type {ReactEchartsRef} from 'sentry/types/echarts';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {EventsStats} from 'sentry/types/organization';
import type {EventView} from 'sentry/utils/discover/eventView';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useReleaseStats} from 'sentry/utils/useReleaseStats';
import {createReleaseBuckets} from 'sentry/views/explore/releases/releaseBubbles/utils/createReleaseBuckets';

import {
  getEventsStatsHashWithoutInterval,
  issueDetailsEventsApiOptions,
  issueDetailsEventsStatsApiOptions,
  useIssueDetailsEventView,
} from './hooks/issueDetailsEventsQuery';
import {useIssueDetails} from './context';
import type {EventGraphLegendSelected} from './eventGraphChart';
import {getEventGraphInterval, getMaxBars} from './eventGraphInterval';
import {
  EVENT_GRAPH_HEIGHT,
  EventGraphPreview,
  type EventGraphPreviewLegendItem,
  type EventGraphPreviewMarker,
  type EventGraphPreviewSeries,
} from './eventGraphPreview';
import {Tab} from './types';
import {useGroupDetailsRoute} from './useGroupDetailsRoute';

enum EventGraphSeries {
  EVENT = 'event',
  USER = 'user',
}

interface EventGraphProps {
  event: Event | undefined;
  group: Group;
  /**
   * Configures showing releases on the chart as bubbles or lines. This is used
   * when showing the chart inside of the flyout drawer. Bubbles are shown when
   * this prop is anything besides "line".
   */
  showReleasesAs: 'line' | 'bubble';
  className?: string;
  /**
   * Disables navigation via router when the chart is zoomed. This is so the
   * release bubbles can zoom in on the chart when it renders and not trigger
   * navigation (which would update the page filters and affect the main
   * chart).
   */
  disableZoomNavigation?: boolean;
  eventView?: EventView;
  ref?: React.Ref<ReactEchartsRef>;
  /**
   * Enable/disables showing the event and user summary
   */
  showSummary?: boolean;

  style?: React.CSSProperties;
}

function createSeries(stats: EventsStats | undefined) {
  return (stats?.data ?? []).map(([timestamp, countData]) => ({
    name: timestamp * 1000, // s -> ms
    value: countData?.[0]?.count ?? 0,
  }));
}

type EventGraphChartModule = typeof import('./eventGraphChart');

let chartModule: EventGraphChartModule | undefined;
let chartPromise: Promise<void> | undefined;
const chartListeners = new Set<() => void>();

function subscribeToChart(listener: () => void) {
  chartListeners.add(listener);
  return () => {
    chartListeners.delete(listener);
  };
}

/**
 * Downloads the interactive chart together with echarts, so the chart can
 * paint as soon as it mounts.
 */
function loadEventGraphChart() {
  chartPromise ??= Promise.all([import('./eventGraphChart'), loadEchartsCore()]).then(
    ([module]) => {
      chartModule = module;
      for (const listener of chartListeners) {
        listener();
      }
    },
    error => {
      // Let the next interaction try again
      chartPromise = undefined;
      throw error;
    }
  );
  return chartPromise;
}

export function EventGraph({
  group,
  event,
  eventView: eventViewProps,
  disableZoomNavigation = false,
  showReleasesAs,
  showSummary = true,
  ref,
  ...styleProps
}: EventGraphProps) {
  const theme = useResolvedTheme();
  const organization = useOrganization();
  const location = useLocation();
  const [visibleSeries, setVisibleSeries] = useState(EventGraphSeries.EVENT);
  const {dispatch} = useIssueDetails();
  const {currentTab} = useGroupDetailsRoute();
  // Undefined until the chart is measured, so the stats aren't fetched at a
  // guessed interval first.
  const [maxBars, setMaxBars] = useState<number>();

  // Wait for resizes (like a side panel animating open) to settle so only the
  // final size is fetched.
  const setMaxBarsAfterResize = useDebouncedCallback(setMaxBars, {wait: 150});

  // Measure as soon as the chart mounts, then whenever it resizes
  const chartContainerRef = useCallback(
    (element: HTMLDivElement) => {
      setMaxBars(getMaxBars(element.clientWidth));
      const observer = new ResizeObserver(() =>
        setMaxBarsAfterResize(getMaxBars(element.clientWidth))
      );
      observer.observe(element);
      return () => observer.disconnect();
    },
    [setMaxBarsAfterResize]
  );

  // The interactive chart and echarts are only downloaded once someone
  // interacts with the graph. Until then a static drawing stands in for it.
  const chart = useSyncExternalStore(subscribeToChart, () => chartModule);
  const [isChartPainted, setIsChartPainted] = useState(false);
  const handleChartRendered = useCallback(() => setIsChartPainted(true), []);
  const loadChart = useCallback(() => void loadEventGraphChart(), []);

  // A parent holding the chart ref needs the echarts instance, and a session
  // that has already downloaded echarts has nothing to save by waiting.
  const needsChart = ref !== undefined || getLoadedEcharts() !== undefined;
  useEffect(() => {
    if (needsChart) {
      void loadEventGraphChart();
    }
  }, [needsChart]);

  const eventViewHook = useIssueDetailsEventView({group});
  const eventView = eventViewProps || eventViewHook;

  // Size the bars to the chart. Only the stats queries use this interval, so
  // resizing doesn't refetch anything else.
  const interval = getEventGraphInterval(
    {start: eventView.start, end: eventView.end, period: eventView.statsPeriod},
    maxBars ?? 0
  );
  const graphEventView = eventView.clone();
  graphEventView.interval = interval;

  const statsOptions = issueDetailsEventsStatsApiOptions({
    eventView: graphEventView,
    group,
    location,
    organization,
    referrer: 'issue_details.streamline_graph',
  });
  const statsHash = getEventsStatsHashWithoutInterval(statsOptions.queryKey);
  const {
    data: groupStats,
    isPending: isLoadingStats,
    error,
  } = useQuery({
    ...statsOptions,
    enabled: maxBars !== undefined,
    // Keep the old bars while a resize refetches them at a new interval
    placeholderData: (previousData, previousQuery) =>
      previousQuery &&
      getEventsStatsHashWithoutInterval(previousQuery.queryKey) === statsHash
        ? previousData
        : undefined,
  });

  const shouldShowBubbles = showReleasesAs !== 'line';

  const noQueryEventView = graphEventView.clone();
  noQueryEventView.query = `issue.id:${group.id}`;
  noQueryEventView.environment = [];

  const isUnfilteredStatsEnabled =
    eventView.query !== noQueryEventView.query || eventView.environment.length > 0;
  const unfilteredStatsOptions = issueDetailsEventsStatsApiOptions({
    eventView: noQueryEventView,
    group,
    location,
    organization,
    referrer: 'issue_details.streamline_graph',
  });
  const unfilteredStatsHash = getEventsStatsHashWithoutInterval(
    unfilteredStatsOptions.queryKey
  );
  const {data: unfilteredGroupStats} = useQuery({
    ...unfilteredStatsOptions,
    enabled: isUnfilteredStatsEnabled && maxBars !== undefined,
    placeholderData: (previousData, previousQuery) =>
      previousQuery &&
      getEventsStatsHashWithoutInterval(previousQuery.queryKey) === unfilteredStatsHash
        ? previousData
        : undefined,
  });

  // Unique users can't be summed across buckets, so the total is its own query
  const {data: uniqueUsersCount, isPending: isPendingUniqueUsersCount} = useQuery(
    issueDetailsEventsApiOptions<{data: Array<{'count_unique(user)': number}>}>({
      eventView,
      field: ['count_unique(user)'],
      group,
      location,
      organization,
      referrer: 'issue_details.streamline_graph',
    })
  );
  const userCount = uniqueUsersCount?.data[0]?.['count_unique(user)'] ?? 0;

  const {eventSeries, eventCount, userSeries} = useMemo(() => {
    const events = createSeries(groupStats?.['count()']);
    return {
      eventSeries: events,
      eventCount: events.reduce((total, point) => total + point.value, 0),
      userSeries: createSeries(groupStats?.['count_unique(user)']),
    };
  }, [groupStats]);

  const {unfilteredEventSeries, unfilteredUserSeries} = useMemo(
    () => ({
      unfilteredEventSeries: createSeries(unfilteredGroupStats?.['count()']),
      unfilteredUserSeries: createSeries(unfilteredGroupStats?.['count_unique(user)']),
    }),
    [unfilteredGroupStats]
  );

  // Ensure the dropdown can access the new filtered event count. Wait for the
  // stats so the count doesn't flash to zero while they load.
  const hasGroupStats = groupStats !== undefined;
  useEffect(() => {
    if (hasGroupStats) {
      dispatch({type: 'UPDATE_EVENT_COUNT', count: eventCount});
    }
  }, [hasGroupStats, eventCount, dispatch]);

  const [legendSelected, setLegendSelected] =
    useLocalStorageState<EventGraphLegendSelected>('issue-details-graph-legend', {
      'Feature Flags': true,
      Releases: false,
    });
  const handleLegendSelectedChange = useCallback(
    (name: string, selected: boolean) =>
      setLegendSelected(prevState => ({...prevState, [name]: selected})),
    [setLegendSelected]
  );
  const handleLegendToggle = useCallback(
    (name: string) =>
      setLegendSelected(prevState => ({
        ...prevState,
        [name]: !prevState[name as keyof EventGraphLegendSelected],
      })),
    [setLegendSelected]
  );

  const {releases = []} = useReleaseStats(
    {
      projects: eventView.project,
      environments: eventView.environment,
      datetime: {
        start: eventView.start,
        end: eventView.end,
        period: eventView.statsPeriod,
      },
    },
    {staleTime: 0}
  );
  const {flags} = useFlagsInEvent({
    eventId: event?.id,
    groupId: group.id,
    group,
    event,
    query: {
      start: eventView.start,
      end: eventView.end,
      statsPeriod: eventView.statsPeriod,
    },
    enabled: Boolean(event?.id && group.id),
  });

  const previewSeries = useMemo((): EventGraphPreviewSeries[] => {
    const isUsers = visibleSeries === EventGraphSeries.USER;
    const matching = {
      color: isUnfilteredStatsEnabled
        ? theme.tokens.dataviz.semantic.accent
        : theme.tokens.dataviz.semantic.other,
      data: isUsers ? userSeries : eventSeries,
    };
    return isUnfilteredStatsEnabled
      ? [
          {
            color: theme.tokens.dataviz.semantic.other,
            data: isUsers ? unfilteredUserSeries : unfilteredEventSeries,
          },
          matching,
        ]
      : [matching];
  }, [
    visibleSeries,
    isUnfilteredStatsEnabled,
    theme,
    userSeries,
    eventSeries,
    unfilteredUserSeries,
    unfilteredEventSeries,
  ]);

  const eventDateCreated = event?.dateCreated;
  const previewMarkers = useMemo(() => {
    const markers: EventGraphPreviewMarker[] = [];

    if (legendSelected.Releases && !shouldShowBubbles) {
      for (const release of releases) {
        markers.push({
          color: theme.tokens.graphics.accent.vibrant,
          opacity: 0.3,
          time: new Date(release.date).getTime(),
        });
      }
    }

    if (legendSelected['Feature Flags']) {
      for (const flag of flags) {
        markers.push({
          color: theme.colors.pink400,
          opacity: 0.3,
          time: Date.parse(flag.createdAt),
        });
      }
    }

    // The current event is marked on the last bar with events at or before it,
    // and only on the issue details tab
    if (eventDateCreated && currentTab === Tab.DETAILS) {
      const eventTime = new Date(eventDateCreated).getTime();
      const eventBar = eventSeries.findLast(
        point => point.value && point.name <= eventTime
      );
      if (eventBar) {
        markers.push({
          color: theme.tokens.graphics.promotion.vibrant,
          opacity: 1,
          time: eventBar.name,
        });
      }
    }

    return markers;
  }, [
    legendSelected,
    shouldShowBubbles,
    releases,
    flags,
    eventDateCreated,
    currentTab,
    eventSeries,
    theme,
  ]);

  // The same buckets `useReleaseBubbles` makes for the interactive chart
  const releaseBuckets = useMemo(() => {
    const [firstBar, secondBar] = eventSeries;
    const lastBar = eventSeries.at(-1);
    if (
      !shouldShowBubbles ||
      !firstBar ||
      !secondBar ||
      !lastBar ||
      !(releases.length || flags.length)
    ) {
      return [];
    }
    const maxTime = lastBar.name + secondBar.name - firstBar.name;
    return createReleaseBuckets({
      minTime: firstBar.name,
      maxTime,
      finalTime: maxTime,
      releases,
      flags,
      desiredBuckets: eventSeries.length,
    });
  }, [eventSeries, shouldShowBubbles, releases, flags]);

  const previewBubbles = useMemo(() => {
    if (!legendSelected.Releases || !releaseBuckets.length) {
      return null;
    }
    const total = releaseBuckets.reduce(
      (sum, bucket) => sum + bucket.releases.length + bucket.flags.length,
      0
    );
    const average = total / releaseBuckets.length;
    return releaseBuckets.map(bucket => ({
      start: bucket.start,
      end: bucket.end,
      opacity:
        Math.round(((bucket.releases.length + bucket.flags.length) / average) * 50) / 100,
    }));
  }, [legendSelected.Releases, releaseBuckets]);

  const previewLegendItems: EventGraphPreviewLegendItem[] = [];
  if (flags.length) {
    previewLegendItems.push({
      name: 'Feature Flags',
      label: t('Feature Flags'),
      color: theme.colors.pink400,
      selected: legendSelected['Feature Flags'],
    });
  }
  if (shouldShowBubbles ? releaseBuckets.length : releases.length) {
    previewLegendItems.push({
      name: 'Releases',
      label: t('Releases'),
      color: theme.tokens.graphics.accent.vibrant,
      selected: legendSelected.Releases,
    });
  }

  if (error) {
    const detail = error instanceof RequestError ? error.responseJSON?.detail : undefined;
    const message =
      (typeof detail === 'string' ? detail : detail?.message) ?? error.message;
    return (
      <Alert variant="danger" {...styleProps}>
        {tct('Graph Query Error: [message]', {message})}
      </Alert>
    );
  }

  const isLoading = isLoadingStats || isPendingUniqueUsersCount;

  return (
    <Grid columns="auto 1fr" {...styleProps}>
      {showSummary ? (
        <SummaryContainer>
          {isLoading ? (
            <Fragment>
              <GraphButton disabled label={t('Events')} />
              <GraphButton disabled label={t('Users')} />
            </Fragment>
          ) : (
            <Fragment>
              <GraphButton
                onClick={() => setVisibleSeries(EventGraphSeries.EVENT)}
                disabled={visibleSeries === EventGraphSeries.EVENT}
                label={tn('Event', 'Events', eventCount)}
                count={String(eventCount)}
              />
              <GraphButton
                onClick={() => setVisibleSeries(EventGraphSeries.USER)}
                disabled={visibleSeries === EventGraphSeries.USER}
                label={tn('User', 'Users', userCount)}
                count={String(userCount)}
              />
            </Fragment>
          )}
        </SummaryContainer>
      ) : (
        <div />
      )}
      <Container
        role="figure"
        ref={chartContainerRef}
        position="relative"
        padding={{zero: 'sm 0', '5xl': 'sm md sm 0'}}
        width="calc(100% + 2px)"
      >
        {isLoading ? (
          <Placeholder height="100px" testId="event-graph-loading" />
        ) : (
          // Keyboard focus doesn't load the chart: the legend buttons of the
          // static drawing are the only focusable part of the graph, and
          // swapping in the chart would remove the one that has focus.
          <ChartArea onPointerEnter={loadChart} onTouchStart={loadChart}>
            {isChartPainted ? null : (
              <EventGraphPreview
                series={previewSeries}
                markers={previewMarkers}
                bubbles={previewBubbles}
                legendItems={previewLegendItems}
                onLegendToggle={handleLegendToggle}
                utc={location.query.utc === 'true'}
                datetime={{
                  start: eventView.start,
                  end: eventView.end,
                  period: eventView.statsPeriod,
                }}
              />
            )}
            {chart ? (
              // Stay hidden under the static drawing until echarts has painted
              <div style={isChartPainted ? undefined : {visibility: 'hidden'}}>
                <chart.EventGraphChart
                  ref={ref}
                  disableZoomNavigation={disableZoomNavigation}
                  event={event}
                  eventSeries={eventSeries}
                  eventView={eventView}
                  flags={flags}
                  group={group}
                  isUnfilteredStatsEnabled={isUnfilteredStatsEnabled}
                  legendSelected={legendSelected}
                  onLegendSelectedChange={handleLegendSelectedChange}
                  onRendered={handleChartRendered}
                  releases={releases}
                  showReleasesAs={showReleasesAs}
                  unfilteredEventSeries={unfilteredEventSeries}
                  unfilteredUserSeries={unfilteredUserSeries}
                  userSeries={userSeries}
                  visibleSeries={visibleSeries}
                />
              </div>
            ) : null}
          </ChartArea>
        )}
      </Container>
    </Grid>
  );
}

function GraphButton({
  label,
  count,
  ...props
}: {label: string; count?: string} & Partial<ButtonProps>) {
  return (
    <Container height="unset" padding="xs lg">
      {layoutProps => (
        <Button
          aria-label={`${t('Toggle graph series')} - ${label}`}
          {...mergeProps(props, layoutProps)}
        >
          <Stack gap="xs">
            <Text size="sm">{label}</Text>
            <Text size="lg">{count ? formatAbbreviatedNumber(count) : '-'}</Text>
          </Stack>
        </Button>
      )}
    </Container>
  );
}

function SummaryContainer(props: FlexProps) {
  return <Stack padding="lg xs lg lg" gap="sm" radius="md" {...props} />;
}

const ChartArea = styled('div')`
  position: relative;
  height: ${EVENT_GRAPH_HEIGHT}px;
`;
