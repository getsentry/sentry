import type {ReactNode} from 'react';

import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {useRenderToString} from '@sentry/scraps/renderToString';

import {ECHARTS_MISSING_DATA_VALUE} from 'sentry/utils/timeSeries/timeSeriesItemToEChartsDataPoint';

import {renderAnomalyDelta, renderAnomalyTooltipDetails} from './anomalyTooltip';

const threshold = 5.2;
const anomaly = {
  range: {
    start: new Date('2026-12-02T11:05:00Z').getTime(),
    end: new Date('2026-12-02T14:05:00Z').getTime(),
  },
  isOngoing: false,
};

function getOptions(formatValue = (value: number) => `${value}M`) {
  const {result} = renderHookWithProviders(useRenderToString);
  // The tooltip renders outside React's tree, so tests wrap it in `act`
  const renderToString = (node: ReactNode) => {
    let html = '';
    act(() => {
      html = result.current(node);
    });
    return html;
  };
  return {formatValue, renderToString, utc: true};
}

/**
 * The tooltip text, as the user reads it
 */
function textOf(html: string): string {
  const container = document.createElement('div');
  container.innerHTML = html;
  return container.textContent ?? '';
}

describe('renderAnomalyDelta', () => {
  it('shows how far a value is above the threshold', () => {
    expect(textOf(renderAnomalyDelta(7.2, threshold, getOptions()))).toBe('+2M');
  });

  it('shows nothing at or below the threshold, or without one', () => {
    const options = getOptions();
    expect(renderAnomalyDelta(4, threshold, options)).toBe('');
    expect(renderAnomalyDelta(5.2, threshold, options)).toBe('');
    expect(renderAnomalyDelta(7.2, null, options)).toBe('');
  });

  it('shows nothing for missing values', () => {
    // ECharts passes `'-'` for empty buckets
    const missing = ECHARTS_MISSING_DATA_VALUE as unknown as number;
    expect(renderAnomalyDelta(missing, threshold, getOptions())).toBe('');
  });
});

describe('renderAnomalyTooltipDetails', () => {
  it('shows the threshold and when the anomaly started and ended', () => {
    // Intl may separate the time from AM/PM with a narrow no-break space
    expect(
      textOf(renderAnomalyTooltipDetails(anomaly, threshold, getOptions())).replace(
        /\s/g,
        ' '
      )
    ).toBe('threshold5.2MStartedDec 2, 2026 11:05 AMEndedDec 2, 2026 2:05 PM');
  });

  it('marks an anomaly that runs to the last bucket as ongoing', () => {
    const html = renderAnomalyTooltipDetails(
      {...anomaly, isOngoing: true},
      threshold,
      getOptions()
    );

    expect(textOf(html)).toContain('EndedOngoing');
  });

  it('shows nothing outside anomalies', () => {
    expect(renderAnomalyTooltipDetails(null, threshold, getOptions())).toBe('');
  });
});

describe('anomaly tooltip rounding', () => {
  it('rounds large values, and keeps precision for small ones', () => {
    const options = getOptions(value =>
      value.toLocaleString(undefined, {maximumFractionDigits: 4})
    );
    const largeThreshold = 5_123_456.7891;

    expect(textOf(renderAnomalyDelta(6_500_000, largeThreshold, options))).toBe(
      '+1,376,543'
    );
    expect(
      textOf(renderAnomalyTooltipDetails(anomaly, largeThreshold, options))
    ).toContain('threshold5,123,457');
    expect(textOf(renderAnomalyDelta(0.0123, 0.004567, options))).toBe('+0.0077');
  });
});
