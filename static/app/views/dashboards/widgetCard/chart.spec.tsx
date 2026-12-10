import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {WidgetFixture} from 'sentry-fixture/widget';
import {WidgetQueryFixture} from 'sentry-fixture/widgetQuery';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {TableDataWithTitle} from 'sentry/utils/discover/discoverQuery';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';

import WidgetCardChart from './chart';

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

  describe('big number', () => {
    const bigNumberWidget = WidgetFixture({
      displayType: DisplayType.BIG_NUMBER,
      queries: [
        WidgetQueryFixture({
          columns: [],
          aggregates: ['p50(span.duration)'],
          fields: ['p50(span.duration)'],
        }),
      ],
    });

    it('renders 0 when a numeric aggregate has a null value', () => {
      render(
        <WidgetCardChart
          widget={bigNumberWidget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'p50(span.duration)': null}],
              meta: {fields: {'p50(span.duration)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('0')).toBeInTheDocument();
    });

    it('renders no threshold indicator when a numeric aggregate has a null value', () => {
      render(
        <WidgetCardChart
          widget={{...bigNumberWidget, thresholds: {max_values: {max1: 100, max2: 200}}}}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'p50(span.duration)': null}],
              meta: {fields: {'p50(span.duration)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('0')).toBeInTheDocument();
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });

    it('renders 0 when a numeric aggregate returns no rows', () => {
      render(
        <WidgetCardChart
          widget={bigNumberWidget}
          tableResults={[
            {title: '', data: [], meta: {fields: {'p50(span.duration)': 'number'}}},
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('0')).toBeInTheDocument();
    });

    it('renders (no value) when a numeric aggregate has a null value in the widget viewer', () => {
      render(
        <WidgetCardChart
          widget={bigNumberWidget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'p50(span.duration)': null}],
              meta: {fields: {'p50(span.duration)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
          showEmptyNumberAsNoValue
        />,
        {organization}
      );

      expect(screen.getByText('(no value)')).toBeInTheDocument();
    });

    it('renders a placeholder when an equation has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['equation|count() / count()'],
            fields: ['equation|count() / count()'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'equation|count() / count()': null}],
              meta: {fields: {'equation|count() / count()': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when an apdex aggregate has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['apdex(span.duration,300)'],
            fields: ['apdex(span.duration,300)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'apdex(span.duration,300)': null}],
              meta: {fields: {'apdex(span.duration,300)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a user misery aggregate has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['user_misery(300)'],
            fields: ['user_misery(300)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'user_misery(300)': null}],
              meta: {fields: {'user_misery(300)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a rate aggregate has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['failure_rate()'],
            fields: ['failure_rate()'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'failure_rate()': null}],
              meta: {fields: {'failure_rate()': 'percentage'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a score field has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['avg(measurements.score.total)'],
            fields: ['avg(measurements.score.total)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'avg(measurements.score.total)': null}],
              meta: {fields: {'avg(measurements.score.total)': 'score'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a score measurement has a null value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['p75(measurements.score.lcp)'],
            fields: ['p75(measurements.score.lcp)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'p75(measurements.score.lcp)': null}],
              meta: {fields: {'p75(measurements.score.lcp)': 'number'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a non-numeric field has no value', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['any(transaction)'],
            fields: ['any(transaction)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [{id: '1', 'any(transaction)': null}],
              meta: {fields: {'any(transaction)': 'string'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });

    it('renders a placeholder when a release health aggregate returns no rows', () => {
      const widget = WidgetFixture({
        displayType: DisplayType.BIG_NUMBER,
        widgetType: WidgetType.RELEASE,
        queries: [
          WidgetQueryFixture({
            columns: [],
            aggregates: ['crash_free_rate(session)'],
            fields: ['crash_free_rate(session)'],
          }),
        ],
      });

      render(
        <WidgetCardChart
          widget={widget}
          tableResults={[
            {
              title: '',
              data: [],
              meta: {fields: {'crash_free_rate(session)': 'percentage'}},
            },
          ]}
          loading={false}
          selection={PageFiltersFixture()}
        />,
        {organization}
      );

      expect(screen.getByText('—')).toBeInTheDocument();
    });
  });
});
