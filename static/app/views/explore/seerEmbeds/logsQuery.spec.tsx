import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {getEmbedLinkHref} from 'sentry-test/seerEmbedTestUtils';

import {SeerMarkdown} from 'sentry/components/seer/markdown';

jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

const TIME_SERIES = [
  {
    yAxis: 'count(message)',
    meta: {interval: 3_600_000, valueType: 'integer', valueUnit: null},
    values: [
      {timestamp: 1_700_000_000_000, value: 12},
      {timestamp: 1_700_003_600_000, value: null},
      {timestamp: 1_700_007_200_000, value: 30},
    ],
  },
];

function ExampleLogsQueryEmbed({data}: {data: Record<string, unknown>}) {
  const tag = `{% logsQuery %}${JSON.stringify(data)}{% /logsQuery %}`;
  return <SeerMarkdown raw={tag} />;
}

describe('logs query embed', () => {
  it('forwards log transformations and the interval to events-timeseries', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{
          mode: 'aggregate',
          query: 'severity:error',
          interval: '5m',
          transformations: [['fill(locf)', 'smooth(sma,3)']],
        }}
      />,
      {
        organization: OrganizationFixture({
          features: ['explore-interpolation-and-smoothing'],
        }),
      }
    );

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();
    expect(timeseries).toHaveBeenCalledWith(
      '/organizations/org-slug/events-timeseries/',
      expect.objectContaining({
        query: expect.objectContaining({
          dataset: 'ourlogs',
          yAxis: ['count(message)'],
          query: 'severity:error',
          interval: '5m',
          'transformations[0]': ['fill(locf)', 'smooth(sma,3)'],
        }),
      })
    );
  });

  it('warns without fetching a chart when log transformations are unavailable', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{mode: 'aggregate', transformations: [['fill(zero)']]}}
      />,
      {organization: OrganizationFixture({features: []})}
    );

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Chart transformations are not available for this organization'
    );
    expect(timeseries).not.toHaveBeenCalled();
  });

  it('builds a logs query using the logs-prefixed params', () => {
    const href = getEmbedLinkHref('logsQuery', 'Error logs', {
      query: 'severity:error',
      mode: 'samples',
      statsPeriod: '24h',
      title: 'Error logs',
    });

    expect(href).toContain('/organizations/org-slug/explore/logs/');
    expect(href).toContain('logsQuery=severity%3Aerror');
    expect(href).toContain('mode=samples');
  });

  it('previews log rows under a timeseries', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            id: '1',
            timestamp: '2026-08-27T12:00:00Z',
            message: 'Connection refused',
            severity: 'error',
            severity_number: 17,
          },
          {
            id: '2',
            timestamp: '2026-08-27T12:01:00Z',
            message: 'Retrying',
            severity: 'warn',
            severity_number: 13,
          },
        ],
      },
    });

    render(
      <ExampleLogsQueryEmbed
        data={{query: 'severity:error', mode: 'samples', statsPeriod: '24h'}}
      />
    );

    expect(await screen.findByText('Connection refused')).toBeInTheDocument();
    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();
    // Each sample row leads with the logs table's severity dot.
    expect(screen.getAllByTestId('seer-log-severity')).toHaveLength(2);

    await waitFor(() => {
      expect(table).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'ourlogs',
            // The Logs page's own default sample columns, plus what the
            // severity dot and precise timestamp need.
            field: [
              'timestamp',
              'message',
              'severity',
              'severity_number',
              'timestamp_precise',
            ],
            per_page: 5,
            query: 'severity:error',
          }),
        })
      );
    });

    await waitFor(() => {
      expect(timeseries).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'ourlogs',
            // Explore's Logs chart starts on 5m buckets for a day.
            interval: '5m',
            // A samples query names no aggregate, so it charts log volume.
            yAxis: ['count(message)'],
          }),
        })
      );
    });
  });

  it('splits a grouped aggregate into a series per group', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{severity: 'error', 'count(message)': 42}]},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{
          query: '',
          mode: 'aggregate',
          groupBy: ['severity'],
          yAxes: ['count(message)'],
          statsPeriod: '7d',
        }}
      />
    );

    expect(await screen.findByText('error')).toBeInTheDocument();

    await waitFor(() => {
      expect(timeseries).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({groupBy: ['severity'], topEvents: 5}),
        })
      );
    });
  });

  it('ranks the chart groups by the sort the table uses', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{severity: 'error', 'count(message)': 42}]},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{
          query: '',
          mode: 'aggregate',
          groupBy: ['severity'],
          yAxes: ['count(message)'],
          sort: 'severity',
          statsPeriod: '7d',
        }}
      />
    );

    expect(await screen.findByText('error')).toBeInTheDocument();

    // `topEvents` keeps five groups; ranking them any other way than the table
    // does would leave the legend describing rows that aren't shown.
    await waitFor(() => {
      expect(timeseries).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({query: expect.objectContaining({sort: 'severity'})})
      );
    });

    await waitFor(() => {
      expect(table).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({query: expect.objectContaining({sort: 'severity'})})
      );
    });
  });

  it('sorts the table and chart groups by an aggregate the embed names', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{severity: 'error', 'count(message)': 42}]},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{
          query: '',
          mode: 'aggregate',
          groupBy: ['severity'],
          // The sort names the first y-axis, so falling back to the trailing
          // one would rank the rows by something else.
          yAxes: ['count(message)', 'count_unique(trace)'],
          sort: '-count(message)',
          statsPeriod: '7d',
        }}
      />
    );

    expect(await screen.findByText('error')).toBeInTheDocument();

    // `EventView` keeps only the alias spelling, and drops a sort in any other.
    await waitFor(() => {
      expect(table).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({sort: '-count_message'}),
        })
      );
    });

    await waitFor(() => {
      expect(timeseries).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({sort: '-count_message'}),
        })
      );
    });
  });

  it('leaves the chart unsorted when an aggregate has no groups to rank', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{query: 'severity:error', mode: 'samples', statsPeriod: '24h'}}
      />
    );

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();

    await waitFor(() => {
      expect(timeseries).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.not.objectContaining({sort: expect.anything()}),
        })
      );
    });
  });

  it('sorts samples newest first when their fields omit the timestamp', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{message: 'Connection refused'}]},
    });

    // The logs dataset rejects an orderby that names no selected column, but
    // samples always fetch the timestamp their rows lead with.
    render(
      <ExampleLogsQueryEmbed
        data={{
          query: 'severity:error',
          mode: 'samples',
          fields: ['message'],
          statsPeriod: '24h',
        }}
      />
    );

    expect(await screen.findByText('Connection refused')).toBeInTheDocument();

    await waitFor(() => {
      expect(table).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            field: [
              'message',
              'severity',
              'severity_number',
              'timestamp',
              'timestamp_precise',
            ],
            sort: '-timestamp',
          }),
        })
      );
    });
  });

  it('ignores a sort naming a column the query never selected', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{timestamp: '2026-08-27T12:00:00Z', message: 'Retrying'}]},
    });

    render(
      <ExampleLogsQueryEmbed
        data={{query: '', mode: 'samples', sort: '-span.duration', statsPeriod: '24h'}}
      />
    );

    expect(await screen.findByText('Retrying')).toBeInTheDocument();

    await waitFor(() => {
      expect(table).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({query: expect.objectContaining({sort: '-timestamp'})})
      );
    });
  });

  it('drops the table when an aggregate groups by nothing', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: TIME_SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });

    render(
      <ExampleLogsQueryEmbed data={{query: '', mode: 'aggregate', statsPeriod: '24h'}} />
    );

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(table).not.toHaveBeenCalled();
  });
});
