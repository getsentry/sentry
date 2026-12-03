import {useCallback, useMemo, useRef} from 'react';
import clamp from 'lodash/clamp';
import {parseAsInteger, useQueryStates} from 'nuqs';

import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {useBarsPerAnnotationBucket} from 'sentry/components/charts/bands/annotationBucketSize';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {FocusArea} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/focusArea';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';

import type {AnnotationCategoryColors} from './annotationCategoryColors';
import {ANNOTATION_LIST_PARSERS} from './useAnnotationListRows';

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

export function getAnnotationBucket(
  time: number,
  interval: number,
  timeRange: TimeRange
): number {
  const bounds = bucketedRange(interval, timeRange);
  return clamp(
    Math.floor(time / interval) * interval,
    bounds.start,
    bounds.end - interval
  );
}

export function annotationsToSeries(
  items: readonly AnnotationItem[],
  interval: number,
  timeRange: TimeRange
): Partial<Record<AnnotationCategory, TimeSeries>> {
  if (items.length === 0 || interval <= 0) {
    return {};
  }

  const bounds = bucketedRange(interval, timeRange);
  const firstTimestamp = bounds.start;
  const lastTimestamp = bounds.end - interval;
  const countByCategoryAndTimestamp = new Map<AnnotationCategory, Map<number, number>>();
  for (const item of items) {
    const timestamp = getAnnotationBucket(item.start, interval, timeRange);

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
  timeRange: TimeRange;
}

export function AnnotationsChart({
  items,
  colors,
  interval,
  timeRange,
}: AnnotationsChartProps) {
  const [{contextStart, contextEnd}, setFocusQuery] = useQueryStates(
    {...ANNOTATION_FOCUS_PARSERS, contextPage: ANNOTATION_LIST_PARSERS.contextPage},
    {history: 'replace'}
  );
  const {start: rangeStart, end: rangeEnd} = timeRange;
  const intervalMs = intervalToMilliseconds(interval);
  const bounds = bucketedRange(intervalMs, timeRange);
  const containerRef = useRef<HTMLDivElement>(null);
  // One bar per annotations band chip, so the chart reads like the band
  const chipDuration =
    intervalMs *
    useBarsPerAnnotationBucket(containerRef, (bounds.end - bounds.start) / intervalMs);
  const focusBucket = useCallback(
    ({start, end}: TimeRange) =>
      void setFocusQuery({contextStart: start, contextEnd: end, contextPage: null}),
    [setFocusQuery]
  );

  const plottables = useMemo((): Plottable[] => {
    const range = {start: rangeStart, end: rangeEnd};
    const series = annotationsToSeries(items, chipDuration, range);

    const bars = annotationCategoriesIn(items).map(
      category =>
        new Bars(series[category]!, {
          stack: STACK_NAME,
          // Leaves room on either side of the bar for the focus highlight
          barWidth: '50%',
          color: colors[category],
          alias: ANNOTATION_CATEGORIES[category].label,
          onClick: ({timestamp}) =>
            focusBucket({start: timestamp, end: timestamp + chipDuration}),
        })
    );
    if (bars.length === 0) {
      return bars;
    }

    const areas: FocusArea[] = [];
    const focus =
      defined(contextStart) && defined(contextEnd)
        ? clipFocus({start: contextStart, end: contextEnd}, chipDuration, range)
        : null;
    if (focus) {
      areas.push(
        new FocusArea(focus, {
          name: FOCUS_AREA_NAME,
          dataType: 'integer',
          barInterval: chipDuration,
        })
      );
    }
    return [...bars, ...areas];
  }, [
    items,
    colors,
    chipDuration,
    focusBucket,
    contextStart,
    contextEnd,
    rangeStart,
    rangeEnd,
  ]);
  const pinnedItems = useMemo(() => items.filter(item => item.pinned), [items]);

  return (
    <Stack gap="md">
      <Container ref={containerRef} height={CHART_HEIGHT}>
        {plottables.length > 0 ? (
          <TimeSeriesWidgetVisualization
            plottables={plottables}
            annotations={pinnedItems}
            showAnnotationBand={false}
            onAnnotationClick={focusBucket}
            showLegend="never"
            disableZoom
            cursor="crosshair"
            yAxisMinInterval={1}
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
