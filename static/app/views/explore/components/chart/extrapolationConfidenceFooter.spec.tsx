import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {Thresholds} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/thresholds';

import {
  ExtrapolationConfidenceFooter,
  hasLowConfidencePlottables,
  shouldShowExtrapolationConfidenceFooter,
} from './extrapolationConfidenceFooter';

describe('ExtrapolationConfidenceFooter', () => {
  it('renders nothing when no data is extrapolated', () => {
    const {container} = render(
      <ExtrapolationConfidenceFooter
        plottables={[
          makeLine([{sampleRate: 1}, {sampleRate: 1}]),
          makeLine([{sampleRate: 1}], 'max(span.duration)'),
          new Thresholds({thresholds: {max_values: {max1: 100}, unit: null}}),
        ]}
      />
    );

    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when extrapolated data is high confidence', () => {
    const {container} = render(
      <ExtrapolationConfidenceFooter
        plottables={[
          makeLine([{sampleRate: 1}, {sampleRate: 1}]),
          makeLine([{sampleRate: 0.5, confidence: 'high'}]),
        ]}
      />
    );

    expect(container).toBeEmptyDOMElement();
  });

  it('shows the low confidence warning when any data is low confidence', () => {
    const {container} = render(
      <ExtrapolationConfidenceFooter
        plottables={[
          makeLine([{sampleRate: 0.5, confidence: 'high'}]),
          makeLine([
            {sampleRate: 0.5, confidence: 'high'},
            {sampleRate: 0.01, confidence: 'low'},
          ]),
        ]}
      />
    );

    expect(container).toHaveTextContent('Data is of low confidence. Learn more');
    expect(screen.getByRole('link', {name: 'Learn more'})).toHaveAttribute(
      'href',
      'https://docs.sentry.io/concepts/key-terms/sample-rates/#balance-sample-rates-with-data-confidence'
    );
  });

  it('names sampled aggregates that cannot be extrapolated', () => {
    const {container} = render(
      <ExtrapolationConfidenceFooter
        plottables={[
          makeLine([{sampleRate: 0.5, confidence: 'high'}], 'avg(span.duration)'),
          makeLine([{sampleRate: 0.5, confidence: 'high'}], 'p100(span.duration)'),
          makeLine([{sampleRate: 0.5, confidence: 'high'}], 'p100(span.self_time)'),
          makeLine(
            [{sampleRate: 0.5, confidence: 'high'}],
            'count_unique_if(`span.op:db`,user)'
          ),
        ]}
      />
    );

    expect(container).toHaveTextContent(
      'p100, count_unique data is of low confidence. Learn more'
    );
  });
});

describe('hasLowConfidencePlottables', () => {
  it('is true only when some plottable has low confidence data', () => {
    expect(hasLowConfidencePlottables([])).toBe(false);
    expect(
      hasLowConfidencePlottables([makeLine([{sampleRate: 0.5, confidence: 'high'}])])
    ).toBe(false);
    expect(
      hasLowConfidencePlottables([
        makeLine([{sampleRate: 0.5, confidence: 'high'}]),
        makeLine([{sampleRate: 0.01, confidence: 'low'}]),
      ])
    ).toBe(true);
  });

  it('is false for sampled sensitive aggregates without low confidence data', () => {
    expect(
      hasLowConfidencePlottables([
        makeLine([{sampleRate: 0.5, confidence: 'high'}], 'min(span.duration)'),
      ])
    ).toBe(false);
  });
});

describe('shouldShowExtrapolationConfidenceFooter', () => {
  it('is true when some plottable has low confidence data', () => {
    expect(
      shouldShowExtrapolationConfidenceFooter([
        makeLine([{sampleRate: 0.01, confidence: 'low'}]),
      ])
    ).toBe(true);
  });

  it('is true only when a sensitive aggregate is sampled', () => {
    expect(
      shouldShowExtrapolationConfidenceFooter([
        makeLine([{sampleRate: 1}], 'min(span.duration)'),
      ])
    ).toBe(false);
    expect(
      shouldShowExtrapolationConfidenceFooter([
        makeLine([{sampleRate: 0.5, confidence: 'high'}], 'min(span.duration)'),
      ])
    ).toBe(true);
  });
});

function makeLine(points: Array<Partial<TimeSeriesItem>>, yAxis = 'eps()') {
  return new Line(
    TimeSeriesFixture({
      yAxis,
      values: points.map((point, index) => ({timestamp: index, value: 1, ...point})),
    })
  );
}
