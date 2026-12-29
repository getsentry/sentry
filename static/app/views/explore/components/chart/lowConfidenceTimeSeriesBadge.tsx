import {IconWarning} from '@sentry/icons/warning';

import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {plottablesAreMostlyLowConfidence} from 'sentry/views/dashboards/widgets/plottablesAreMostlyLowConfidence';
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
        aria-label={t('Low confidence')}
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
 * Whether a chart should show `LowConfidenceTimeSeriesBadge`.
 */
export function useShowLowConfidenceTimeSeriesBadge({
  plottables,
  enabled = true,
}: UseShowLowConfidenceTimeSeriesBadgeParams): boolean {
  const organization = useOrganization();

  return (
    enabled &&
    organization.features.includes('data-browsing-time-series-confidence') &&
    plottablesAreMostlyLowConfidence(plottables, MOSTLY_LOW_CONFIDENCE_THRESHOLD)
  );
}
