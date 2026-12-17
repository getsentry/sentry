import type {CallbackDataParams} from 'echarts/types/dist/shared';

import {Container} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {truncationFormatter} from 'sentry/components/charts/utils';
import {TooltipSeriesMarker} from 'sentry/views/dashboards/widgets/common/tooltipSeriesMarker';
import {smartRound} from 'sentry/views/detectors/utils/anomalyThresholdSeries';

interface TooltipSeriesRowProps {
  color: CallbackDataParams['color'];
  label: string;
  value: React.ReactNode;
  labelSuffix?: string;
}

/**
 * A series row in the chart tooltip. The tooltip's `.tooltip-series > div` rule
 * lays it out, the same as the rows `getFormatter` renders.
 */
export function TooltipSeriesRow({
  color,
  label,
  labelSuffix,
  value,
}: TooltipSeriesRowProps) {
  return (
    <div>
      <span className="tooltip-label">
        <TooltipSeriesMarker
          markerColor={typeof color === 'string' ? color : 'transparent'}
        />{' '}
        <strong>
          {truncationFormatter(label, true, false)}
          {labelSuffix ? (
            <Text variant="muted" trim={false}>
              {` · ${labelSuffix}`}
            </Text>
          ) : null}
        </strong>
      </span>{' '}
      {value}
    </div>
  );
}

interface ThresholdDeltaProps {
  formatValue: (value: number) => string;
  threshold: number | undefined;
  value: number;
}

/**
 * How far a value is above a threshold, in red, to show before the value.
 * Nothing at or below the threshold, or without one.
 */
export function ThresholdDelta({formatValue, threshold, value}: ThresholdDeltaProps) {
  if (threshold === undefined || !Number.isFinite(value) || value <= threshold) {
    return null;
  }
  return (
    <Container as="span" paddingRight="md">
      <Text variant="danger" trim={false}>
        {/* Thresholds like Prophet's bounds aren't whole numbers, so round like detector charts do */}
        +{formatValue(smartRound(value - threshold))}
      </Text>
    </Container>
  );
}
