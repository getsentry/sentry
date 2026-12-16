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
import {Thresholds} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/thresholds';

import {
  isMostlyLowConfidence,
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

function bucketsWithLowCount(total: number, lowCount: number) {
  return Array.from({length: total}, (_, index) =>
    index < lowCount ? {confidence: 'low' as const} : {}
  );
}

describe('isMostlyLowConfidence', () => {
  it('is false without time series data', () => {
    expect(isMostlyLowConfidence([])).toBe(false);
    expect(
      isMostlyLowConfidence([
        new Thresholds({thresholds: {max_values: {max1: 100}, unit: null}}),
      ])
    ).toBe(false);
  });

  it('is true only when low confidence covers more than 95% of the range', () => {
    expect(isMostlyLowConfidence([makeLine(bucketsWithLowCount(20, 19))])).toBe(false);
    expect(isMostlyLowConfidence([makeLine(bucketsWithLowCount(40, 39))])).toBe(true);
  });

  it('counts low confidence from any series', () => {
    const firstHalfLow = makeLine([{confidence: 'low'}, {confidence: 'low'}, {}, {}]);
    const secondHalfLow = makeLine([{}, {}, {confidence: 'low'}, {confidence: 'low'}]);

    expect(isMostlyLowConfidence([firstHalfLow])).toBe(false);
    expect(isMostlyLowConfidence([firstHalfLow, secondHalfLow])).toBe(true);
  });

  it('ignores incomplete buckets', () => {
    expect(
      isMostlyLowConfidence([
        makeLine([
          {confidence: 'low'},
          {confidence: 'low'},
          {confidence: 'low'},
          {incomplete: true},
        ]),
      ])
    ).toBe(true);
  });
});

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
  const mostlyLowConfidence = [makeLine(bucketsWithLowCount(40, 39))];

  it('is true when almost all data is low confidence', () => {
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
