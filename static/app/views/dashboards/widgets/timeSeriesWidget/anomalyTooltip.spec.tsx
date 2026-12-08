import type {ReactNode} from 'react';

import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {useRenderToString} from '@sentry/scraps/renderToString';

import {renderAnomalyDelta, renderAnomalyDetails} from './anomalyTooltip';

const anomaly = {
  threshold: 5.2,
  anomaly: {
    range: {
      start: new Date('2026-12-02T11:05:00Z').getTime(),
      end: new Date('2026-12-02T14:05:00Z').getTime(),
    },
    index: 0,
    isOngoing: false,
  },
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
  it('shows how far any value is above the threshold, anomalous or not', () => {
    const options = getOptions();
    expect(textOf(renderAnomalyDelta(7.2, anomaly, options))).toBe('+2M');
    expect(textOf(renderAnomalyDelta(7.2, {...anomaly, anomaly: null}, options))).toBe(
      '+2M'
    );
  });

  it('shows nothing at or below the threshold, or without one', () => {
    const options = getOptions();
    expect(renderAnomalyDelta(4, anomaly, options)).toBe('');
    expect(renderAnomalyDelta(5.2, anomaly, options)).toBe('');
    expect(renderAnomalyDelta(7.2, {...anomaly, threshold: null}, options)).toBe('');
    expect(renderAnomalyDelta(6.5, null, options)).toBe('');
  });
});

describe('renderAnomalyDetails', () => {
  it('shows the threshold and when the anomaly started and ended', () => {
    expect(textOf(renderAnomalyDetails(anomaly, getOptions()))).toBe(
      'threshold5.2MStartedDec 02 11:05amEndedDec 02 2:05pm'
    );
  });

  it('marks an anomaly that runs to the last bucket as ongoing', () => {
    const html = renderAnomalyDetails(
      {...anomaly, anomaly: {...anomaly.anomaly, isOngoing: true}},
      getOptions()
    );

    expect(textOf(html)).toContain('EndedOngoing');
  });

  it('shows nothing outside anomalies', () => {
    expect(renderAnomalyDetails({...anomaly, anomaly: null}, getOptions())).toBe('');
  });
});

describe('anomaly tooltip rounding', () => {
  it('rounds large values, and keeps precision for small ones', () => {
    const options = getOptions(value =>
      value.toLocaleString(undefined, {maximumFractionDigits: 4})
    );
    const counts = {...anomaly, threshold: 5_123_456.7891};

    expect(textOf(renderAnomalyDelta(6_500_000, counts, options))).toBe('+1,376,543');
    expect(textOf(renderAnomalyDetails(counts, options))).toContain('threshold5,123,457');
    expect(
      textOf(renderAnomalyDelta(0.0123, {...counts, threshold: 0.004567}, options))
    ).toBe('+0.0077');
  });
});
