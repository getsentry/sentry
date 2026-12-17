import {render} from 'sentry-test/reactTestingLibrary';

import {ThresholdDelta} from './tooltipSeriesRow';

const formatValue = (value: number) => `${value}M`;

describe('ThresholdDelta', () => {
  it('shows how far a value is above the threshold', () => {
    const {container} = render(
      <ThresholdDelta value={7.2} threshold={5.2} formatValue={formatValue} />
    );
    expect(container).toHaveTextContent('+2M');
  });

  it('shows nothing at or below the threshold, or without one', () => {
    for (const [value, threshold] of [
      [4, 5.2],
      [5.2, 5.2],
      [7.2, undefined],
    ] as const) {
      const {container, unmount} = render(
        <ThresholdDelta value={value} threshold={threshold} formatValue={formatValue} />
      );
      expect(container).toBeEmptyDOMElement();
      unmount();
    }
  });

  it('rounds large deltas, and keeps precision for small ones', () => {
    const format = (value: number) =>
      value.toLocaleString(undefined, {maximumFractionDigits: 4});

    const {container, rerender} = render(
      <ThresholdDelta value={6_500_000} threshold={5_123_456.7891} formatValue={format} />
    );
    expect(container).toHaveTextContent('+1,376,543');

    rerender(<ThresholdDelta value={0.0123} threshold={0.004567} formatValue={format} />);
    expect(container).toHaveTextContent('+0.0077');
  });
});
