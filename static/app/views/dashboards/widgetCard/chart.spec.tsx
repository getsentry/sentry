import {HeatMapSeriesFixture} from 'sentry-fixture/heatMapSeries';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {WidgetFixture} from 'sentry-fixture/widget';
import {WidgetQueryFixture} from 'sentry-fixture/widgetQuery';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {BaseChart} from 'sentry/components/charts/baseChart';
import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import {DisplayType} from 'sentry/views/dashboards/types';
import {LOW_CONFIDENCE_CELLS_NAME} from 'sentry/views/dashboards/widgets/heatMapWidget/settings';

import WidgetCardChart from './chart';

jest.mock('sentry/components/charts/baseChart', () => {
  const actual = jest.requireActual('sentry/components/charts/baseChart');
  return {...actual, BaseChart: jest.fn(actual.BaseChart)};
});

describe('WidgetCardChart', () => {
  const organization = OrganizationFixture();

  function renderChart(tableResults: TableDataWithTitle[], columns: string[]) {
    const widget = WidgetFixture({
      displayType: DisplayType.CATEGORICAL_BAR,
      queries: [
        WidgetQueryFixture({
          columns,
          aggregates: ['count()'],
          fields: [...columns, 'count()'],
        }),
      ],
    });

    return render(
      <WidgetCardChart
        widget={widget}
        tableResults={tableResults}
        loading={false}
        selection={PageFiltersFixture()}
      />,
      {organization}
    );
  }

  it('renders "No Data" when no row has a plottable value', () => {
    renderChart(
      [
        {
          title: '',
          data: [
            {id: '1', workflowName: 'A'},
            {id: '2', workflowName: 'B'},
          ],
          meta: {fields: {workflowName: 'string', 'count()': 'integer'}},
        },
      ],
      ['workflowName']
    );

    expect(screen.getByRole('heading', {name: 'No data to plot.'})).toBeInTheDocument();
  });

  it('renders "No Data" when the widget has no X-axis column', () => {
    renderChart(
      [
        {
          title: '',
          data: [{id: '1', 'count()': 5}],
          meta: {fields: {'count()': 'integer'}},
        },
      ],
      []
    );

    expect(screen.getByRole('heading', {name: 'No data to plot.'})).toBeInTheDocument();
  });

  it.each([
    {features: ['data-browsing-time-series-confidence'], isMarked: true},
    {features: [], isMarked: false},
  ])(
    'marks low confidence heat map cells: $isMarked with features $features',
    ({features, isMarked}) => {
      render(
        <WidgetCardChart
          widget={WidgetFixture({displayType: DisplayType.HEATMAP})}
          heatmapResults={HeatMapSeriesFixture({
            values: [{xAxis: 0, yAxis: 0, zAxis: 1, confidence: 'low'}],
          })}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization: OrganizationFixture({features})}
      );

      const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
      expect(series?.some(({id}) => id === LOW_CONFIDENCE_CELLS_NAME)).toBe(isMarked);
    }
  );
});
