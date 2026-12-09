import * as React from 'react';
import ReactEchartsCore from 'echarts-for-react/lib/core';
import {ThemeFixture} from 'sentry-fixture/theme';

import {render, waitFor} from 'sentry-test/reactTestingLibrary';

import {BaseChart} from './baseChart';

const theme = ThemeFixture();

jest.mock('echarts-for-react/lib/core', () => {
  return jest.fn(() => null);
});

type EchartsRuntime = typeof import('./echartsRuntime');

let mockRuntime: EchartsRuntime | undefined;

jest.mock('./echartsRuntime', () => {
  const actual = jest.requireActual<EchartsRuntime>('./echartsRuntime');
  return {
    ...actual,
    useEchartsCore: (...args: Parameters<EchartsRuntime['useEchartsCore']>) =>
      (mockRuntime ?? actual).useEchartsCore(...args),
  };
});

/**
 * The test setup loads echarts before every spec. This is a second copy of
 * the runtime that has not loaded anything yet.
 */
function loadUnloadedRuntime() {
  let runtime: EchartsRuntime | undefined;
  jest.isolateModules(() => {
    jest.doMock('react', () => React);
    runtime = jest.requireActual<EchartsRuntime>('./echartsRuntime');
  });
  jest.dontMock('react');
  return runtime;
}

describe('BaseChart', () => {
  beforeEach(() => {
    jest.mocked(ReactEchartsCore).mockClear();
    mockRuntime = undefined;
  });

  it('renders with grey dotted previous period when using only a single series', async () => {
    render(
      <BaseChart
        colors={['#444674', '#d6567f', '#f2b712']}
        previousPeriod={[{seriesName: 'count()', data: [{value: 123, name: Date.now()}]}]}
      />
    );
    await waitFor(() => expect(ReactEchartsCore).toHaveBeenCalled());
    const series = jest.mocked(ReactEchartsCore).mock.calls[0]![0].option.series;
    expect(series).toHaveLength(1);
    expect(series[0].lineStyle.color).toEqual(theme.tokens.dataviz.semantic.neutral);
    expect(series[0].lineStyle.type).toBe('dotted');
  });

  it('renders with lightened colored dotted previous period when using multiple series', async () => {
    render(
      <BaseChart
        colors={['#444674', '#d6567f', '#f2b712']}
        previousPeriod={[
          {seriesName: 'count()', data: [{value: 123, name: Date.now()}]},
          {seriesName: 'count_unique(user)', data: [{value: 123, name: Date.now()}]},
          {seriesName: 'failure_count()', data: [{value: 123, name: Date.now()}]},
        ]}
      />
    );
    await waitFor(() => expect(ReactEchartsCore).toHaveBeenCalled());
    const series = jest.mocked(ReactEchartsCore).mock.calls.at(-1)![0].option.series;
    expect(series).toHaveLength(3);
    expect(series[0].lineStyle.color).toBe('rgb(98, 100, 146)');
    expect(series[0].lineStyle.type).toBe('dotted');
    expect(series[1].lineStyle.color).toBe('rgb(244, 116, 157)');
    expect(series[1].lineStyle.type).toBe('dotted');
    expect(series[2].lineStyle.color).toBe('rgb(255, 213, 48)');
    expect(series[2].lineStyle.type).toBe('dotted');
  });

  it('keeps a rendered chart mounted while the chart types it starts to need load', async () => {
    const lineSeries = {type: 'line' as const, data: [1]};
    const scatterSeries = {type: 'scatter' as const, data: [1]};
    const seriesTypes = () =>
      jest
        .mocked(ReactEchartsCore)
        .mock.calls.at(-1)![0]
        .option.series.map((s: {type: string}) => s.type);

    mockRuntime = loadUnloadedRuntime();
    const {rerender} = render(<BaseChart series={[lineSeries]} />);
    await waitFor(() => expect(ReactEchartsCore).toHaveBeenCalled());
    expect(seriesTypes()).toEqual(['line']);

    jest.mocked(ReactEchartsCore).mockClear();
    rerender(<BaseChart series={[lineSeries, scatterSeries]} />);

    // Scatter is not registered yet, so the chart keeps what it was showing
    expect(ReactEchartsCore).toHaveBeenCalled();
    expect(seriesTypes()).toEqual(['line']);

    await waitFor(() => expect(seriesTypes()).toEqual(['line', 'scatter']));
  });
});
