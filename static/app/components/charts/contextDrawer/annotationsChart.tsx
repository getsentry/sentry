import {useMemo} from 'react';
import {parseAsInteger} from 'nuqs';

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
import {t, tn} from 'sentry/locale';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

const STACK_NAME = 'annotations';

export const ANNOTATION_FOCUS_PARSERS = {
  contextStart: parseAsInteger,
  contextEnd: parseAsInteger,
};

const CHART_HEIGHT = '112px';

export function annotationsToSeries(
  items: readonly AnnotationItem[],
  interval: number
): Partial<Record<AnnotationCategory, TimeSeries>> {
  if (items.length === 0 || interval <= 0) {
    return {};
  }

  const countByCategoryAndTimestamp = new Map<AnnotationCategory, Map<number, number>>();
  let firstTimestamp = Infinity;
  let lastTimestamp = -Infinity;
  for (const item of items) {
    const timestamp = Math.floor(item.start / interval) * interval;
    firstTimestamp = Math.min(firstTimestamp, timestamp);
    lastTimestamp = Math.max(lastTimestamp, timestamp);

    const countByTimestamp =
      countByCategoryAndTimestamp.get(item.category) ?? new Map<number, number>();
    countByTimestamp.set(timestamp, (countByTimestamp.get(timestamp) ?? 0) + 1);
    countByCategoryAndTimestamp.set(item.category, countByTimestamp);
  }

  // Bars only stack when every series has a value at the same timestamps, and
  // the chart expects no gaps between buckets, so zerofill each category onto
  // every bucket between the first and last annotation.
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
  const plottables = useMemo(() => {
    const series = annotationsToSeries(items, intervalToMilliseconds(interval));

    return annotationCategoriesIn(items).map(
      category =>
        new Bars(series[category]!, {
          stack: STACK_NAME,
          color: colors[category],
          alias: ANNOTATION_CATEGORIES[category].label,
        })
    );
  }, [items, colors, interval]);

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
