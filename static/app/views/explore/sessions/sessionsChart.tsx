import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  AnnotationClickHandler,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {
  getDiffInMinutes,
  GranularityLadder,
  ONE_WEEK,
} from 'sentry/components/charts/utils';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useFetchEventsTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {Widget} from 'sentry/views/dashboards/widgets/widget/widget';
import {COUNTER_GRANULARITIES} from 'sentry/views/insights/database/settings';

import {
  classifierRateField,
  markerRateField,
  SESSIONS_COUNT,
  SESSIONS_REFERRER,
  useSessionClassifiers,
} from './api';
import {LocalRulesBadge} from './classifierVerdicts';
import type {HealthMarker} from './types';

export const HEALTHY_RATE = 'healthy_rate()';
export const HEALTHY_USER_RATE = 'healthy_user_rate()';
export const CRASH_FREE_RATE = 'crash_free_rate()';
/**
 * Every classifier's rate: of the sessions it looked at, the share it matched.
 */
export const CLASSIFIER_RATES = 'classifier_rates';

export const VISUALIZE_OPTIONS = [
  {value: HEALTHY_RATE, label: t('Healthy sessions')},
  {value: HEALTHY_USER_RATE, label: t('Healthy users')},
  {value: CRASH_FREE_RATE, label: t('Crash-free sessions')},
  {value: CLASSIFIER_RATES, label: t('Classifier rates')},
] as const;

export type VisualizeOption = (typeof VISUALIZE_OPTIONS)[number]['value'];

interface SessionsChartProps {
  query: string;
  visualize: VisualizeOption;
  /**
   * Annotations pinned on the plot: the session regressions open in the range.
   */
  annotations?: AnnotationItem[];
  /**
   * Attributes to split the sessions by, one line per combination of their values.
   */
  groupBy?: string[];
  marker?: HealthMarker | null;
  onAnnotationClick?: AnnotationClickHandler;
}

/**
 * A grouped chart plots the groups with the most sessions.
 */
export const TOP_GROUPS = 5;

const GROUPED_SESSION_GRANULARITIES = new GranularityLadder([
  ...COUNTER_GRANULARITIES.steps,
  // Over a week, each group has few sessions per bucket. Three-hour buckets keep
  // those small samples from making the lines jump between 0% and 100%.
  [ONE_WEEK, '3h'],
]);

/**
 * The share of healthy sessions (or users, or crash-free sessions) over time,
 * optionally one line per combination of the `groupBy` values. With a marker selected and no
 * grouping, the marker's rate is plotted as well.
 */
export function SessionsChart({
  query,
  visualize,
  groupBy = [],
  marker,
  annotations,
  onAnnotationClick,
}: SessionsChartProps) {
  const {selection} = usePageFilters();
  const isClassifierRates = visualize === CLASSIFIER_RATES;
  const {classifiers} = useSessionClassifiers();
  const isGrouped = groupBy.length > 0;
  const ungrouped = useUngroupedSeries({
    query,
    visualize,
    marker,
    enabled: !isGrouped && !isClassifierRates,
  });
  const grouped = useGroupedSeries({
    query,
    visualize,
    groupBy: isClassifierRates ? [] : groupBy,
  });
  const rates = useClassifierRateSeries({
    query,
    attributes: classifiers.map(classifier => classifier.attribute),
    enabled: isClassifierRates,
  });
  const {timeSeries, isPending, error} = isClassifierRates
    ? rates
    : isGrouped
      ? grouped
      : ungrouped;
  const label =
    VISUALIZE_OPTIONS.find(option => option.value === visualize)?.label ?? visualize;
  const classifierNames = new Map(
    classifiers.map(classifier => [
      classifierRateField(classifier.attribute),
      classifier.name,
    ])
  );
  const plottables = timeSeries.map(
    series =>
      new Line(series, {
        // Grouped series are named after their group; ungrouped ones after what
        // they show.
        alias: isClassifierRates
          ? (classifierNames.get(series.yAxis) ?? series.yAxis)
          : isGrouped
            ? undefined
            : series.yAxis === visualize
              ? label
              : (marker?.name ?? series.yAxis),
      })
  );

  let visualization: React.ReactNode;
  if (isPending) {
    visualization = <TimeSeriesWidgetVisualization.LoadingPlaceholder />;
  } else if (error) {
    visualization = (
      <Container position="absolute" inset={0}>
        <Widget.WidgetError error={error} />
      </Container>
    );
  } else if (plottables.every(plottable => plottable.timeSeries.values.length === 0)) {
    visualization = <TimeSeriesWidgetVisualization.NoData />;
  } else {
    visualization = (
      <TimeSeriesWidgetVisualization
        pageFilters={selection}
        plottables={plottables}
        showLegend={isGrouped || marker || isClassifierRates ? 'always' : 'never'}
        pinnedAnnotations={annotations?.length ? annotations : undefined}
        onAnnotationClick={onAnnotationClick}
      />
    );
  }

  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      data-test-id="sessions-chart"
    >
      <Stack gap="md">
        <Flex gap="sm" align="baseline">
          <Text bold>{label}</Text>
          {isClassifierRates && (
            <Text variant="muted" size="sm">
              {t('of the sessions each classifier looked at')}
            </Text>
          )}
          {isClassifierRates && <LocalRulesBadge model={classifiers[0]?.model} />}
          {isGrouped && !isClassifierRates && (
            <Text variant="muted" size="sm">
              {t('by %s', groupBy.join(', '))}
            </Text>
          )}
          {marker && !isGrouped && (
            <Text variant="muted" size="sm">
              {t('with %s', marker.name)}
            </Text>
          )}
        </Flex>
        <Container position="relative" height="260px">
          {visualization}
        </Container>
      </Stack>
    </Container>
  );
}

interface SeriesResult {
  error: Error | null;
  isPending: boolean;
  timeSeries: TimeSeries[];
}

function useUngroupedSeries({
  query,
  visualize,
  marker,
  enabled,
}: {
  enabled: boolean;
  marker: HealthMarker | null | undefined;
  query: string;
  visualize: VisualizeOption;
}): SeriesResult {
  const yAxis = marker ? [visualize, markerRateField(marker.query)] : [visualize];
  const {data, isPending, error} = useFetchEventsTimeSeries(
    DiscoverDatasets.SESSIONS,
    {yAxis, query, enabled},
    `${SESSIONS_REFERRER}.chart`
  );
  return {timeSeries: data?.timeSeries ?? [], isPending, error};
}

/**
 * One series per classifier: `classifier_rate(<attribute>)` over time.
 */
function useClassifierRateSeries({
  query,
  attributes,
  enabled,
}: {
  attributes: string[];
  enabled: boolean;
  query: string;
}): SeriesResult {
  const yAxis = attributes.map(classifierRateField);
  const {data, isPending, error} = useFetchEventsTimeSeries(
    DiscoverDatasets.SESSIONS,
    {yAxis, query, enabled: enabled && yAxis.length > 0},
    `${SESSIONS_REFERRER}.classifier-rates`
  );
  if (enabled && yAxis.length === 0) {
    return {timeSeries: [], isPending: false, error: null};
  }
  return {timeSeries: data?.timeSeries ?? [], isPending, error};
}

/**
 * The groups with the most sessions, one series each, in one top-events request.
 * The backend reads each session once, under its last values of `groupBy`, so the
 * series of a group add up to its row in the table.
 */
function useGroupedSeries({
  query,
  visualize,
  groupBy,
}: {
  groupBy: string[];
  query: string;
  visualize: VisualizeOption;
}): SeriesResult {
  const {selection} = usePageFilters();
  const interval = GROUPED_SESSION_GRANULARITIES.getInterval(
    getDiffInMinutes(selection.datetime)
  );
  const {data, isPending, error} = useFetchEventsTimeSeries(
    DiscoverDatasets.SESSIONS,
    {
      yAxis: [visualize],
      query,
      interval,
      groupBy,
      topEvents: TOP_GROUPS,
      sort: {field: SESSIONS_COUNT, kind: 'desc'},
      enabled: groupBy.length > 0,
    },
    `${SESSIONS_REFERRER}.chart`
  );
  if (groupBy.length === 0) {
    return {timeSeries: [], isPending: true, error: null};
  }
  return {
    // The rest of the sessions, past the top groups, aren't one cohort: leave them out.
    timeSeries: (data?.timeSeries ?? []).filter(series => !series.meta.isOther),
    isPending,
    error,
  };
}
