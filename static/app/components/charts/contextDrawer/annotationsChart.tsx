import {useMemo} from 'react';
import clamp from 'lodash/clamp';
import {parseAsInteger, useQueryStates} from 'nuqs';

import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {usePageFilterDates} from 'sentry/components/checkInTimeline/hooks/useMonitorDates';
import {t, tn} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {FocusArea} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/focusArea';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

const STACK_NAME = 'annotations';
const FOCUS_AREA_NAME = 'focus';

export const ANNOTATION_FOCUS_PARSERS = {
  contextStart: parseAsInteger,
  contextEnd: parseAsInteger,
};

const CHART_HEIGHT = '112px';

function bucketedRange(interval: number, timeRange: TimeRange): TimeRange {
  const bucketOf = (time: number) => Math.floor(time / interval) * interval;
  return {start: bucketOf(timeRange.start), end: bucketOf(timeRange.end - 1) + interval};
}

/**
 * The focus stays in the URL when the page time range changes, so clip it to
 * the chart's buckets. Any part past them would widen the X axis.
 */
export function clipFocus(
  focus: TimeRange,
  interval: number,
  timeRange: TimeRange
): TimeRange | null {
  const bounds = bucketedRange(interval, timeRange);
  const start = Math.max(focus.start, bounds.start);
  const end = Math.min(focus.end, bounds.end);
  return start < end ? {start, end} : null;
}

export function annotationsToSeries(
  items: readonly AnnotationItem[],
  interval: number,
  timeRange: TimeRange
): Partial<Record<AnnotationCategory, TimeSeries>> {
  if (items.length === 0 || interval <= 0) {
    return {};
  }

  const bucketOf = (time: number) => Math.floor(time / interval) * interval;
  const bounds = bucketedRange(interval, timeRange);
  const firstTimestamp = bounds.start;
  const lastTimestamp = bounds.end - interval;
  const countByCategoryAndTimestamp = new Map<AnnotationCategory, Map<number, number>>();
  for (const item of items) {
    const timestamp = clamp(bucketOf(item.start), firstTimestamp, lastTimestamp);

    const countByTimestamp =
      countByCategoryAndTimestamp.get(item.category) ?? new Map<number, number>();
    countByTimestamp.set(timestamp, (countByTimestamp.get(timestamp) ?? 0) + 1);
    countByCategoryAndTimestamp.set(item.category, countByTimestamp);
  }

  // Bars only stack when every series has a value at the same timestamps, and
  // the chart expects no gaps between buckets, so zerofill each category onto
  // every bucket of the time range.
  const timestamps: number[] = [];
  for (
    let timestamp = firstTimestamp;
    timestamp <= lastTimestamp;
    timestamp += interval
  ) {
    timestamps.push(timestamp);
  }

  const seriesByCategory: Partial<Record<AnnotationCategory, TimeSeries>> = {};
  for (const [category, countByTimestamp] of countByCategoryAndTimestamp) {
    seriesByCategory[category] = {
      yAxis: ANNOTATION_CATEGORIES[category].label,
      meta: {valueType: 'integer', valueUnit: null, interval},
      values: timestamps.map(timestamp => ({
        timestamp,
        value: countByTimestamp.get(timestamp) ?? 0,
      })),
    };
  }

  return seriesByCategory;
}

interface AnnotationsChartProps {
  colors: AnnotationCategoryColors;
  interval: string;
  items: readonly AnnotationItem[];
}

export function AnnotationsChart({items, colors, interval}: AnnotationsChartProps) {
  const [{contextStart, contextEnd}] = useQueryStates(ANNOTATION_FOCUS_PARSERS);
  const {since, until} = usePageFilterDates();
  const rangeStart = since.getTime();
  const rangeEnd = until.getTime();

  const plottables = useMemo((): Plottable[] => {
    const intervalMs = intervalToMilliseconds(interval);
    const timeRange = {start: rangeStart, end: rangeEnd};
    const series = annotationsToSeries(items, intervalMs, timeRange);

    const bars = annotationCategoriesIn(items).map(
      category =>
        new Bars(series[category]!, {
          stack: STACK_NAME,
          // Leaves room on either side of the bar for the focus highlight
          barWidth: '50%',
          color: colors[category],
          alias: ANNOTATION_CATEGORIES[category].label,
        })
    );
    const focus =
      defined(contextStart) && defined(contextEnd) && bars.length > 0
        ? clipFocus({start: contextStart, end: contextEnd}, intervalMs, timeRange)
        : null;
    return focus
      ? [
          ...bars,
          new FocusArea(focus, {
            name: FOCUS_AREA_NAME,
            dataType: 'integer',
            barInterval: intervalMs,
          }),
        ]
      : bars;
  }, [items, colors, interval, contextStart, contextEnd, rangeStart, rangeEnd]);

  return (
    <Stack gap="md">
      <Stack gap="sm">
        <Heading as="h2" size="lg">
          {tn('%s annotation', '%s annotations', items.length)}
        </Heading>
        <Text size="sm">
          {t('Your releases, flag changes, and filters are listed below.')}
        </Text>
      </Stack>
      <Container height={CHART_HEIGHT}>
        {plottables.length > 0 ? (
          <TimeSeriesWidgetVisualization
            plottables={plottables}
            showLegend="never"
            disableZoom
          />
        ) : (
          <Flex height="100%" align="center">
            <EmptyState
              title={t('No annotation types selected.')}
              description={t('Select a type in the menu below to see its annotations.')}
            />
          </Flex>
        )}
      </Container>
    </Stack>
  );
}
