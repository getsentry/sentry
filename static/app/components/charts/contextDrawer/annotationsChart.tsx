import {useCallback, useMemo, useRef, useState} from 'react';
import {parseAsInteger, useQueryStates} from 'nuqs';

import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationCategory,
  AnnotationClickHandler,
  AnnotationCount,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {useBarsPerAnnotationBucket} from 'sentry/components/charts/bands/annotationBucketSize';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {FocusArea} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/focusArea';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

const STACK_NAME = 'annotations';
const FOCUS_AREA_NAME = 'focus';
const HOVER_AREA_NAME = 'hover';

export const ANNOTATION_FOCUS_PARSERS = {
  contextStart: parseAsInteger,
  contextEnd: parseAsInteger,
};

const CHART_HEIGHT = '112px';
// Stronger than the hovered chip's wash, so the two can be told apart
const FOCUS_AREA_OPACITY = 0.35;

function bucketedRange(interval: number, timeRange: TimeRange): TimeRange {
  const bucketOf = (time: number) => Math.floor(time / interval) * interval;
  return {start: bucketOf(timeRange.start), end: bucketOf(timeRange.end - 1) + interval};
}

/**
 * Widens the focus to whole bars, since one from the main chart's band can be
 * narrower than a bar here. The focus also stays in the URL when the page time
 * range changes, so clip it to the chart's buckets. Any part past them would
 * widen the X axis.
 */
export function clipFocus(
  focus: TimeRange,
  interval: number,
  timeRange: TimeRange
): TimeRange | null {
  const bounds = bucketedRange(interval, timeRange);
  const start = Math.max(Math.floor(focus.start / interval) * interval, bounds.start);
  const end = Math.min(Math.ceil(focus.end / interval) * interval, bounds.end);
  return start < end ? {start, end} : null;
}

export function getAnnotationBucket(
  time: number,
  interval: number,
  timeRange: TimeRange
): number {
  const bounds = bucketedRange(interval, timeRange);
  return Math.max(
    Math.min(Math.floor(time / interval) * interval, bounds.end - interval),
    bounds.start
  );
}

export function annotationsToSeries(
  counts: readonly AnnotationCount[],
  interval: number,
  timeRange: TimeRange
): Partial<Record<AnnotationCategory, TimeSeries>> {
  if (counts.length === 0 || interval <= 0) {
    return {};
  }

  const bounds = bucketedRange(interval, timeRange);
  const firstTimestamp = bounds.start;
  const lastTimestamp = bounds.end - interval;
  const countByCategoryAndTimestamp = new Map<AnnotationCategory, Map<number, number>>();
  for (const {category, count, start} of counts) {
    const timestamp = getAnnotationBucket(start, interval, timeRange);

    const countByTimestamp =
      countByCategoryAndTimestamp.get(category) ?? new Map<number, number>();
    countByTimestamp.set(timestamp, (countByTimestamp.get(timestamp) ?? 0) + count);
    countByCategoryAndTimestamp.set(category, countByTimestamp);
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
  counts: readonly AnnotationCount[];
  dataset: DiscoverDatasets;
  interval: string;
  pinned: AnnotationItem[];
  source: DroppedDataAnalyticsSource;
  timeRange: TimeRange;
}

export function AnnotationsChart({
  counts,
  pinned,
  colors,
  dataset,
  interval,
  source,
  timeRange,
}: AnnotationsChartProps) {
  const organization = useOrganization();
  const [{contextStart, contextEnd}, setFocusQuery] = useQueryStates(
    ANNOTATION_FOCUS_PARSERS,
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
      void setFocusQuery({contextStart: start, contextEnd: end}),
    [setFocusQuery]
  );
  const focusMarker = useCallback<AnnotationClickHandler>(
    (range, {categories, count}) => {
      focusBucket(range);
      trackAnalytics('explore.chart_context.annotation_chart_clicked', {
        organization,
        dataset,
        source,
        element: 'marker',
        categories,
        annotation_count: count,
      });
    },
    [focusBucket, organization, dataset, source]
  );
  const [hoveredChip, setHoveredChip] = useState<number | null>(null);

  const plottables = useMemo((): Plottable[] => {
    const range = {start: rangeStart, end: rangeEnd};
    const series = annotationsToSeries(counts, chipDuration, range);
    const categories = annotationCategoriesIn(counts);
    const focusChip = (start: number) => {
      focusBucket({start, end: start + chipDuration});
      const chipCounts = categories
        .map(category => ({
          category,
          count:
            series[category]?.values.find(({timestamp}) => timestamp === start)?.value ??
            0,
        }))
        .filter(({count}) => count > 0);
      trackAnalytics('explore.chart_context.annotation_chart_clicked', {
        organization,
        dataset,
        source,
        element: 'chip',
        categories: chipCounts.map(({category}) => category),
        annotation_count: chipCounts.reduce((total, {count}) => total + count, 0),
      });
    };

    const bars = categories.map(
      category =>
        new Bars(series[category]!, {
          stack: STACK_NAME,
          // Leaves room on either side of the bar for the focus highlight
          barWidth: '50%',
          color: colors[category],
          alias: ANNOTATION_CATEGORIES[category].label,
          onClick: ({timestamp}) => focusChip(timestamp),
          // The axis pointer highlights every category's value in the hovered
          // chip, including empty ones, so only shade chips with annotations
          onHighlight: ({timestamp, value}) => {
            if (value) {
              setHoveredChip(timestamp);
            }
          },
          onDownplay: ({timestamp}) =>
            setHoveredChip(chip => (chip === timestamp ? null : chip)),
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
          opacity: FOCUS_AREA_OPACITY,
        })
      );
    }
    if (defined(hoveredChip)) {
      areas.push(
        new FocusArea(
          {start: hoveredChip, end: hoveredChip + chipDuration},
          {
            name: HOVER_AREA_NAME,
            dataType: 'integer',
            barInterval: chipDuration,
            onClick: ({start}) => focusChip(start),
          }
        )
      );
    }
    return [...bars, ...areas];
  }, [
    counts,
    colors,
    chipDuration,
    focusBucket,
    contextStart,
    contextEnd,
    hoveredChip,
    rangeStart,
    rangeEnd,
    organization,
    dataset,
    source,
  ]);

  return (
    <Stack gap="md">
      <Container ref={containerRef} height={CHART_HEIGHT}>
        {plottables.length > 0 ? (
          <TimeSeriesWidgetVisualization
            plottables={plottables}
            pinnedAnnotations={pinned}
            onAnnotationClick={focusMarker}
            showLegend="never"
            disableZoom
            showTooltip={false}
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
