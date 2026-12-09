import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {BaseChart} from 'sentry/components/charts/baseChart';
import {SeerMarkdown} from 'sentry/components/seer/markdown';

import {seriesFromTimeSeries} from './queryEmbed/queryEmbedChart';
import {Chart} from './chart';
import {renderEmbedMarkdown} from './resourceEmbedTestUtils';

jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

// The tooltip only renders for the chart under the pointer, which a mocked
// chart never is.
jest.mock('sentry/components/charts/utils', () => ({
  ...jest.requireActual('sentry/components/charts/utils'),
  isChartHovered: () => true,
}));

function ExampleChartEmbed({body}: {body: Record<string, unknown>}) {
  return <SeerMarkdown raw={`{% chart %}${JSON.stringify(body)}{% /chart %}`} />;
}

describe('Chart embed', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it.each(['line', 'area', 'bar'] as const)(
    'renders a Dashboard %s time-series visualization',
    async visualization => {
      render(
        <ExampleChartEmbed
          body={{
            title: 'Error volume',
            subtitle: 'Last three hours',
            visualization,
            x_axis: 'time',
            y_axis_unit: 'number',
            series: [
              {
                label: 'Errors',
                data: [
                  {x: '2026-07-30T14:00:00Z', y: 15},
                  {x: '2026-07-30T12:00:00Z', y: 12},
                  {x: '2026-07-30T13:00:00Z', y: 18},
                ],
              },
            ],
          }}
        />
      );

      expect(screen.getByText('Error volume')).toBeInTheDocument();
      expect(screen.getByText('Last three hours')).toBeInTheDocument();
      expect(screen.getByTestId('seer-chart-embed')).toBeInTheDocument();

      await screen.findByTestId('seer-chart-content');
      const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      expect(props.renderer).toBe('canvas');
      expect(props.series).toEqual([
        expect.objectContaining({
          name: 'seer-chart-series-0',
          type: visualization === 'bar' ? 'bar' : 'line',
          data: [
            expect.objectContaining({value: [Date.parse('2026-07-30T12:00:00Z'), 12]}),
            expect.objectContaining({value: [Date.parse('2026-07-30T13:00:00Z'), 18]}),
            expect.objectContaining({value: [Date.parse('2026-07-30T14:00:00Z'), 15]}),
          ],
        }),
      ]);
      expect(props.start).toEqual(new Date('2026-07-30T12:00:00Z'));
      expect(props.end).toEqual(new Date('2026-07-30T14:00:00Z'));
      expect(props.isGroupedByDate).toBe(true);
      if (visualization === 'area') {
        expect(props.series?.[0]).toHaveProperty('areaStyle');
      }
    }
  );

  it('renders category bars with the Dashboard categorical visualization', async () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Errors by status',
          visualization: 'bar',
          x_axis: 'category',
          series: [
            {
              label: 'Errors',
              data: [
                {x: 200, y: 12},
                {x: 500, y: 4},
              ],
            },
          ],
        }}
      />
    );

    await screen.findByTestId('seer-chart-content');
    const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    expect(props.renderer).toBe('canvas');
    expect(props.series).toEqual([
      expect.objectContaining({
        name: 'seer-chart-series-0',
        type: 'bar',
        data: [
          ['200', 12],
          ['500', 4],
        ],
      }),
    ]);
    expect(props.xAxis).toEqual(expect.objectContaining({data: ['200', '500']}));
  });

  it.each([
    ['duration', 500, 500, '500ms'],
    ['percentage', 12.5, 0.125, '12.5%'],
    ['bytes', 1024, 1024, '1.02 kB'],
  ] as const)(
    'uses Dashboard formatting for %s values',
    async (unit, inputValue, chartValue, expected) => {
      render(
        <ExampleChartEmbed
          body={{
            title: 'Metric',
            visualization: 'line',
            x_axis: 'time',
            y_axis_unit: unit,
            series: [
              {
                label: 'Metric',
                data: [
                  {x: '2026-07-30T12:00:00Z', y: inputValue},
                  {x: '2026-07-30T13:00:00Z', y: inputValue},
                ],
              },
            ],
          }}
        />
      );

      await screen.findByTestId('seer-chart-content');
      const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      const formatter = (
        Array.isArray(props.yAxes) ? props.yAxes[0]?.axisLabel?.formatter : undefined
      ) as ((axisValue: number) => string) | undefined;
      expect(props.series?.[0]?.data).toEqual([
        expect.objectContaining({
          value: [Date.parse('2026-07-30T12:00:00Z'), chartValue],
        }),
        expect.objectContaining({
          value: [Date.parse('2026-07-30T13:00:00Z'), chartValue],
        }),
      ]);
      expect(formatter?.(chartValue)).toBe(expected);
    }
  );

  it.each(['not-a-timestamp', 1_785_405_600])(
    'does not render invalid time-axis value %s',
    value => {
      render(
        <ExampleChartEmbed
          body={{
            title: 'Error volume',
            x_axis: 'time',
            series: [{label: 'Errors', data: [{x: value, y: 12}]}],
          }}
        />
      );

      expect(screen.queryByTestId('seer-chart-embed')).not.toBeInTheDocument();
    }
  );

  it.each(['line', 'area'])(
    'renders a category %s chart as bars',
    async visualization => {
      render(
        <ExampleChartEmbed
          body={{
            title: 'Errors by status',
            visualization,
            x_axis: 'category',
            series: [{label: 'Errors', data: [{x: '500', y: 12}]}],
          }}
        />
      );

      expect(screen.getByTestId('seer-chart-embed')).toBeInTheDocument();
      await screen.findByTestId('seer-chart-content');
      const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      expect(props.series).toEqual([
        expect.objectContaining({type: 'bar', data: [['500', 12]]}),
      ]);
    }
  );

  it('reads time-axis values without an offset as UTC', async () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Error volume',
          x_axis: 'time',
          series: [
            {
              label: 'Errors',
              data: [
                {x: '2026-07-30T12:00:00', y: 12},
                {x: '2026-07-30T13:00:00+02:00', y: 18},
              ],
            },
          ],
        }}
      />
    );

    await screen.findByTestId('seer-chart-content');
    const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    expect(props.series?.[0]?.data).toEqual([
      expect.objectContaining({value: [Date.parse('2026-07-30T11:00:00Z'), 18]}),
      expect.objectContaining({value: [Date.parse('2026-07-30T12:00:00Z'), 12]}),
    ]);
    expect(props.start).toEqual(new Date('2026-07-30T11:00:00Z'));
    expect(props.end).toEqual(new Date('2026-07-30T12:00:00Z'));
  });

  it.each(['heatmap', 'wheel'])('does not render removed %s charts', visualization => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Invalid',
          visualization,
          x_axis: 'category',
          series: [{label: 'Errors', data: [{x: '500', y: 12}]}],
        }}
      />
    );

    expect(screen.queryByTestId('seer-chart-embed')).not.toBeInTheDocument();
  });

  it('collapses the plot behind the chart title', async () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Error volume',
          subtitle: 'Last three hours',
          series: [
            {
              label: 'Errors',
              data: [
                {x: '2026-07-30T12:00:00Z', y: 12},
                {x: '2026-07-30T13:00:00Z', y: 18},
              ],
            },
          ],
        }}
      />
    );

    // A chart has no page of its own to link to, so the header carries the
    // toggle alone.
    const toggle = screen.getByRole('button', {name: 'Error volume'});
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByTestId('seer-chart-content')).toBeVisible();

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('seer-chart-content')).not.toBeVisible();
    // The subtitle lives in the panel now, so it collapses with the plot.
    expect(screen.getByText('Last three hours')).not.toBeVisible();
  });

  it('renders historical category charts with legacy names and extra fields', async () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Historical chart',
          visualization: 'bar',
          x_axis: 'category',
          extra: 'ignored',
          series: [
            {
              name: 'Errors',
              data: [
                {x: 200, y: 12},
                {x: 'other', y: 4},
              ],
            },
          ],
        }}
      />
    );

    expect(screen.getByText('Historical chart')).toBeInTheDocument();
    expect(screen.getByTestId('seer-chart-embed')).toBeInTheDocument();
    await screen.findByTestId('seer-chart-content');
    expect(jest.mocked(BaseChart).mock.calls.at(-1)![0].series).toEqual([
      expect.objectContaining({
        type: 'bar',
        data: [
          ['200', 12],
          ['other', 4],
        ],
      }),
    ]);
  });

  it('renders the legacy series name field', () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Legacy chart',
          series: [
            {
              name: 'Errors',
              data: [
                {x: '2026-07-30T12:00:00Z', y: 12},
                {x: '2026-07-30T13:00:00Z', y: 18},
              ],
            },
          ],
        }}
      />
    );

    expect(screen.getByTestId('seer-chart-embed')).toBeInTheDocument();
  });

  it.each(['time', 'category'] as const)(
    'shows the empty state when every %s value is missing',
    async xAxis => {
      render(
        <ExampleChartEmbed
          body={{
            title: 'Error volume',
            visualization: 'bar',
            x_axis: xAxis,
            series: [
              {
                label: 'Errors',
                data: [
                  {x: xAxis === 'time' ? '2026-07-30T12:00:00Z' : '/api/cart', y: null},
                  {x: xAxis === 'time' ? '2026-07-30T13:00:00Z' : '/api/search', y: null},
                ],
              },
            ],
          }}
        />
      );

      expect(await screen.findByText('No data to plot.')).toBeInTheDocument();
      expect(BaseChart).not.toHaveBeenCalled();
    }
  );

  it('passes missing values to the chart as nulls', async () => {
    render(
      <ExampleChartEmbed
        body={{
          title: 'Error volume',
          visualization: 'line',
          x_axis: 'time',
          series: [
            {
              label: 'Errors',
              data: [
                {x: '2026-07-30T12:00:00Z', y: 12},
                {x: '2026-07-30T13:00:00Z', y: null},
                {x: '2026-07-30T14:00:00Z', y: 15},
              ],
            },
          ],
        }}
      />
    );

    await screen.findByTestId('seer-chart-content');
    expect(jest.mocked(BaseChart).mock.calls.at(-1)![0].series).toEqual([
      expect.objectContaining({
        data: [
          expect.objectContaining({value: [Date.parse('2026-07-30T12:00:00Z'), 12]}),
          expect.objectContaining({value: [Date.parse('2026-07-30T13:00:00Z'), '-']}),
          expect.objectContaining({value: [Date.parse('2026-07-30T14:00:00Z'), 15]}),
        ],
      }),
    ]);
  });

  it('draws filled and smoothed values like observed ones and names them in the tooltip', async () => {
    const t0 = '2026-07-30T12:00:00Z';
    const t1 = '2026-07-30T13:00:00Z';
    render(
      <ExampleChartEmbed
        body={{
          title: 'Latency',
          visualization: 'line',
          x_axis: 'time',
          y_axis_unit: 'duration',
          series: [
            {
              label: 'p95',
              data: [
                {x: t0, y: 100, smoothed: true},
                {x: t1, y: 120, filled: true},
              ],
            },
            {
              label: 'p50',
              data: [
                {x: t0, y: 40},
                {x: t1, y: 45},
              ],
            },
          ],
        }}
      />
    );

    await screen.findByTestId('seer-chart-content');
    const props = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    expect(props.series).toEqual([
      expect.objectContaining({
        name: 'seer-chart-series-0',
        data: [
          expect.objectContaining({value: [Date.parse(t0), 100]}),
          expect.objectContaining({value: [Date.parse(t1), 120]}),
        ],
      }),
      expect.objectContaining({name: 'seer-chart-series-1'}),
    ]);

    const formatter = (props.tooltip as {formatter: (params: unknown[]) => string})
      .formatter;
    const tooltipAt = (timestamp: string) =>
      formatter(
        ['seer-chart-series-0', 'seer-chart-series-1'].map((seriesName, seriesIndex) => ({
          seriesName,
          seriesIndex,
          value: [Date.parse(timestamp), 1],
          data: [Date.parse(timestamp), 1],
          axisValue: Date.parse(timestamp),
          marker: '',
        }))
      );
    expect(tooltipAt(t0)).toContain('p95: smoothed value');
    expect(tooltipAt(t1)).toContain('p95: filled value');
    expect(tooltipAt(t1)).not.toContain('p50: ');
  });
});

describe('query chart series', () => {
  it('keeps transformations attached to duplicate axes across groups', () => {
    const timeSeries = ['api', 'api', 'worker', 'worker'].map((service, index) =>
      TimeSeriesFixture({
        yAxis: 'count()',
        groupBy: [{key: 'service.name', value: service}],
        requestedTransformations: ['fill(zero)'],
        values: [{timestamp: 1_700_000_000_000, value: index + 1}],
      })
    );

    expect(
      seriesFromTimeSeries(timeSeries, {
        yAxes: ['count()', 'count()'],
        transformations: [[], ['fill(locf)', 'smooth(sma,3)']],
      })
    ).toEqual([
      {
        label: 'count() : service.name : api',
        data: [{x: '2023-11-14T22:13:20.000Z', y: 1}],
      },
      {
        label: 'count() : service.name : api · fill(locf) → smooth(sma,3)',
        data: [{x: '2023-11-14T22:13:20.000Z', y: 2}],
      },
      {
        label: 'count() : service.name : worker',
        data: [{x: '2023-11-14T22:13:20.000Z', y: 3}],
      },
      {
        label: 'count() : service.name : worker · fill(locf) → smooth(sma,3)',
        data: [{x: '2023-11-14T22:13:20.000Z', y: 4}],
      },
    ]);
  });
});

describe('chart embed at the markdown level', () => {
  const series = [{label: 'Errors', data: [{x: '2026-07-30T14:00:00Z', y: 15}]}];

  it('keeps the heading and drops the plot', () => {
    expect(renderEmbedMarkdown(Chart, 'chart', {title: 'Error rate', series})).toBe(
      'Error rate'
    );
  });

  it('includes the subtitle when there is one', () => {
    expect(
      renderEmbedMarkdown(Chart, 'chart', {
        title: 'Error rate',
        subtitle: 'last 24 hours',
        series,
      })
    ).toBe('Error rate: last 24 hours');
  });
});
