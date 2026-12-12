import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';

interface AnomalyChartProps {
  isLoading: boolean;
  plottables: Plottable[];
  title: string;
  description?: string;
  height?: number;
}

export function AnomalyChart({
  title,
  description,
  plottables,
  isLoading,
  height = 220,
}: AnomalyChartProps) {
  return (
    <Stack gap="sm" borderColor="primary" radius="md" padding="lg">
      <Stack gap="2xs">
        <Heading as="h3" size="md">
          {title}
        </Heading>
        {description ? (
          <Text size="sm" variant="muted">
            {description}
          </Text>
        ) : null}
      </Stack>
      <Stack height={`${height}px`}>
        {isLoading ? (
          <LoadingIndicator />
        ) : plottables.length ? (
          <TimeSeriesWidgetVisualization plottables={plottables} showReleaseAs="none" />
        ) : (
          <TimeSeriesWidgetVisualization.NoData />
        )}
      </Stack>
    </Stack>
  );
}
