import {OrganizationFixture} from 'sentry-fixture/organization';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {
  render,
  renderHookWithProviders,
  screen,
  userEvent,
} from 'sentry-test/reactTestingLibrary';

import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';

import {
  LowConfidenceTimeSeriesBadge,
  useShowLowConfidenceTimeSeriesBadge,
} from './lowConfidenceTimeSeriesBadge';

const interval = 1_000;

function makeLine(items: Array<Partial<TimeSeriesItem>>) {
  return new Line(
    TimeSeriesFixture({
      meta: {valueType: 'number', valueUnit: null, interval},
      values: items.map((item, index) => ({
        timestamp: index * interval,
        value: 1,
        sampleRate: 0.5,
        confidence: 'high',
        ...item,
      })),
    })
  );
}

describe('LowConfidenceTimeSeriesBadge', () => {
  it('explains the warning on hover', async () => {
    render(<LowConfidenceTimeSeriesBadge />);

    await userEvent.hover(screen.getByText('Low confidence'));

    expect(
      await screen.findByText(/The data points were extrapolated from a small number/)
    ).toBeInTheDocument();
  });
});

describe('useShowLowConfidenceTimeSeriesBadge', () => {
  const organization = OrganizationFixture({
    features: ['data-browsing-time-series-confidence'],
  });
  const mostlyLowConfidence = [
    makeLine([{confidence: 'low'}, {confidence: 'low'}, {confidence: 'low'}]),
  ];

  it('is true when the data is mostly low confidence', () => {
    const {result} = renderHookWithProviders(
      () => useShowLowConfidenceTimeSeriesBadge({plottables: mostlyLowConfidence}),
      {organization}
    );

    expect(result.current).toBe(true);
  });

  it('is false when disabled', () => {
    const {result} = renderHookWithProviders(
      () =>
        useShowLowConfidenceTimeSeriesBadge({
          plottables: mostlyLowConfidence,
          enabled: false,
        }),
      {organization}
    );

    expect(result.current).toBe(false);
  });

  it('is false without the confidence flag', () => {
    const {result} = renderHookWithProviders(
      () => useShowLowConfidenceTimeSeriesBadge({plottables: mostlyLowConfidence}),
      {organization: OrganizationFixture()}
    );

    expect(result.current).toBe(false);
  });
});
