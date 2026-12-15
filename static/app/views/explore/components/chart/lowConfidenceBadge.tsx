import {IconWarning} from '@sentry/icons/warning';

import {Tag} from '@sentry/scraps/badge';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {unreachable} from 'sentry/utils/unreachable';
import {ContinuousTimeSeries} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/continuousTimeSeries';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';

const MOSTLY_LOW_CONFIDENCE_THRESHOLD = 0.95;

interface LowConfidenceBadgeProps {
  itemType: 'spans' | 'logs' | 'metrics';
}

/**
 * Title badge for a chart whose data is almost all low confidence, so people
 * see the warning without scanning the chart for hatched areas.
 */
export function LowConfidenceBadge({itemType}: LowConfidenceBadgeProps) {
  return (
    <Tooltip
      skipWrapper
      position="top"
      title={
        <Stack gap="xs">
          <Text bold align="left">
            {t('Low confidence')}
          </Text>
          <Text variant="muted" align="left">
            {getDescription(itemType)}
          </Text>
        </Stack>
      }
    >
      <Tag variant="muted" icon={<IconWarning />}>
        {t('Low confidence')}
      </Tag>
    </Tooltip>
  );
}

function getDescription(itemType: LowConfidenceBadgeProps['itemType']) {
  switch (itemType) {
    case 'spans':
      return t(
        "This chart's data is not reliable. The data points were extrapolated from too few sampled spans."
      );
    case 'logs':
      return t(
        "This chart's data is not reliable. The data points were extrapolated from too few sampled logs."
      );
    case 'metrics':
      return t(
        "This chart's data is not reliable. The data points were extrapolated from too few sampled metrics."
      );
    default:
      return unreachable(itemType);
  }
}

/**
 * Whether low confidence buckets of any plottable cover more than 95% of the
 * time the chart has complete data for.
 */
export function isMostlyLowConfidence(plottables: Plottable[]): boolean {
  const timeSeries = plottables.filter(
    plottable => plottable instanceof ContinuousTimeSeries
  );

  const total = sumDurations(timeSeries.flatMap(plottable => plottable.completeRanges));
  if (total === 0) {
    return false;
  }

  const lowConfidence = sumDurations(
    timeSeries.flatMap(plottable => plottable.lowConfidenceRanges)
  );

  return lowConfidence / total > MOSTLY_LOW_CONFIDENCE_THRESHOLD;
}

function sumDurations(ranges: TimeRange[]): number {
  return mergeTimeRanges(ranges).reduce(
    (total, range) => total + (range.end - range.start),
    0
  );
}
