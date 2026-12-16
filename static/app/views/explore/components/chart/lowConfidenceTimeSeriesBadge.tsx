import {IconWarning} from '@sentry/icons/warning';

import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import {useOrganization} from 'sentry/utils/useOrganization';
import {ContinuousTimeSeries} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/continuousTimeSeries';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {MOSTLY_LOW_CONFIDENCE_THRESHOLD} from 'sentry/views/explore/settings';

/**
 * Title badge for a chart whose data is almost all low confidence, so people
 * see the warning without scanning the chart for hatched areas.
 */
export function LowConfidenceTimeSeriesBadge() {
  return (
    <Tag variant="muted" icon={<IconWarning />}>
      <InfoText
        variant="muted"
        position="top"
        title={
          <Stack gap="xs">
            <Text bold align="left">
              {t('Low confidence')}
            </Text>
            <Text variant="muted" align="left">
              {t(
                "This chart's data is not reliable. The data points were extrapolated from a small number of samples."
              )}
            </Text>
          </Stack>
        }
      >
        {t('Low confidence')}
      </InfoText>
    </Tag>
  );
}

interface UseShowLowConfidenceTimeSeriesBadgeParams {
  plottables: Plottable[];
  enabled?: boolean;
}

/**
 * Whether a chart should show `LowConfidenceTimeSeriesBadge`. Gated by the same flag as
 * the Confidence layer.
 */
export function useShowLowConfidenceTimeSeriesBadge({
  plottables,
  enabled = true,
}: UseShowLowConfidenceTimeSeriesBadgeParams): boolean {
  const organization = useOrganization();

  return (
    enabled &&
    organization.features.includes('data-browsing-time-series-confidence') &&
    isMostlyLowConfidence(plottables)
  );
}

/**
 * Whether low confidence buckets of any plottable cover more than
 * `MOSTLY_LOW_CONFIDENCE_THRESHOLD` of the time the chart has complete data for.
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
