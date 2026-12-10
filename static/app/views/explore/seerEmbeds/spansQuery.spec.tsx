import {OrganizationFixture} from 'sentry-fixture/organization';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import 'sentry-test/seerEmbedTestUtils';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {SeerMarkdown} from 'sentry/components/seer/markdown';

jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

const SERIES = [
  [1_700_000_000, [{count: 5}]],
  [1_700_003_600, [{count: 8}]],
];

function renderEmbed({
  data,
  level = 'block',
}: {
  data: Record<string, unknown>;
  level?: 'block' | 'inline';
}) {
  const tag = `{% spansQuery %}${JSON.stringify(data)}{% /spansQuery %}`;
  return render(<SeerMarkdown raw={level === 'inline' ? `See ${tag}` : tag} />);
}

describe('spans query embed', () => {
  it('uses events-timeseries for transformed spans instead of a raw chart', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: [TimeSeriesFixture({yAxis: 'count(span.duration)'})]},
    });
    const stats = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });
    const data = {
      mode: 'aggregate',
      query: 'span.op:http.server',
      transformations: [['fill(locf)', 'smooth(sma,3)']],
      interval: '5m',
      statsPeriod: '24h',
    };

    render(
      <SeerMarkdown raw={`{% spansQuery %}${JSON.stringify(data)}{% /spansQuery %}`} />,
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
          dataset: 'spans',
          yAxis: ['count(span.duration)'],
          'transformations[0]': ['fill(locf)', 'smooth(sma,3)'],
          interval: '5m',
          query: 'span.op:http.server',
        }),
      })
    );
    expect(stats).not.toHaveBeenCalled();
  });

  it('warns without fetching a transformed or raw chart when transformations are unavailable', async () => {
    const timeseries = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });
    const stats = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });
    const table = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server'}]},
    });
    const data = {
      mode: 'aggregate',
      groupBy: ['span.op'],
      transformations: [['fill(zero)']],
    };

    render(
      <SeerMarkdown raw={`{% spansQuery %}${JSON.stringify(data)}{% /spansQuery %}`} />,
      {organization: OrganizationFixture({features: []})}
    );

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Chart transformations are not available for this organization'
    );
    expect(await screen.findByText('http.server')).toBeInTheDocument();
    expect(table).toHaveBeenCalled();
    expect(timeseries).not.toHaveBeenCalled();
    expect(stats).not.toHaveBeenCalled();
  });

  it('previews five span samples under a count timeseries', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: Array.from({length: 6}, (_, index) => ({
          id: String(index + 1),
          'span.description': `GET /api/${index + 1}`,
          'span.duration': 100 + index,
          'span.op': 'http.server',
        })),
      },
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });

    renderEmbed({
      data: {
        query: 'span.op:http.server',
        mode: 'samples',
        fields: ['span.description', 'span.op', 'span.duration'],
        sort: '-span.duration',
        statsPeriod: '24h',
        title: 'Slow HTTP spans',
      },
    });

    expect(await screen.findByText('GET /api/1')).toBeInTheDocument();
    expect(screen.getByText('GET /api/5')).toBeInTheDocument();
    expect(screen.queryByText('GET /api/6')).not.toBeInTheDocument();
    // The block's name is the collapse toggle; the link out is a separate target.
    expect(screen.getByRole('button', {name: 'Slow HTTP spans'})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'View Spans'})).toHaveAttribute(
      'href',
      expect.stringContaining('/explore/traces/')
    );
    expect(screen.getAllByLabelText('span.op:http.server').length).toBeGreaterThan(0);

    // The chart accompanies the sample rows rather than replacing them.
    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();
    expect(screen.getByRole('table')).toBeInTheDocument();

    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'spans',
            field: ['span.description', 'span.op', 'span.duration'],
            per_page: 5,
            query: 'span.op:http.server',
            sort: '-span.duration',
            statsPeriod: '24h',
          }),
        })
      );
    });

    // A samples query names no aggregate, so it charts Explore's own default
    // visualization as a single total for the period.
    await waitFor(() => {
      expect(statsRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/events-stats/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'spans',
            query: 'span.op:http.server',
            statsPeriod: '24h',
            yAxis: ['count(span.duration)'],
          }),
        })
      );
    });

    // Without group-by columns there is nothing to break the total into, so the
    // grouping params must stay off the request.
    const [, options] = statsRequest.mock.calls.at(-1)!;
    expect(options.query).not.toHaveProperty('field');
    expect(options.query).not.toHaveProperty('topEvents');
  });

  it('previews aggregate spans using API field aliases', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', p95_span_duration: 1234}]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {
        'http.server': {data: SERIES, order: 0},
        'db.query': {data: SERIES, order: 1},
      },
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'aggregate',
        groupBy: ['span.op'],
        yAxes: ['p95(span.duration)'],
        sort: '-p95_span_duration',
        statsPeriod: '7d',
        title: 'p95 by span op',
      },
    });

    expect(await screen.findByText('http.server')).toBeInTheDocument();
    // A duration aggregate reads as a duration, not as a bare millisecond count.
    expect(screen.getByText('1.23s')).toBeInTheDocument();
    // A group-by column is present, so the table is still worth rendering —
    // now beneath the chart.
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByTestId('seer-chart-content')).toBeInTheDocument();

    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'spans',
            field: ['span.op', 'p95(span.duration)'],
            per_page: 5,
            sort: '-p95_span_duration',
            statsPeriod: '7d',
          }),
        })
      );
    });
  });

  it('links an aggregate sort in the spelling Explore validates', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', p95_span_duration: 1234}]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'http.server': {data: SERIES, order: 0}},
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'aggregate',
        groupBy: ['span.op'],
        yAxes: ['p95(span.duration)'],
        // The spelling the events API wants, which Explore's URL param does not.
        sort: '-p95_span_duration',
        statsPeriod: '7d',
        title: 'p95 by span op',
      },
    });

    const link = await screen.findByRole('link', {name: 'View Spans'});
    const {searchParams} = new URL(
      link.getAttribute('href')!,
      'https://sentry.io' // the href is relative; the base is only to parse it
    );

    // Explore validates `aggregateSort` by exact match against its own group-by
    // and y-axis values, so an alias here is dropped and the page silently
    // falls back to its default ordering.
    expect(searchParams.get('aggregateSort')).toBe('-p95(span.duration)');
  });

  it('sends an aggregate sort to the events API in its alias spelling', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', p95_span_duration: 1234}]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'http.server': {data: SERIES, order: 0}},
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'aggregate',
        groupBy: ['span.op'],
        yAxes: ['p95(span.duration)'],
        // The spelling Explore's URL wants, which the events API does not.
        sort: '-p95(span.duration)',
        statsPeriod: '7d',
        title: 'p95 by span op',
      },
    });

    expect(await screen.findByText('http.server')).toBeInTheDocument();

    // Seer may send either spelling, so each edge normalizes rather than
    // trusting what arrived.
    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({sort: '-p95_span_duration'}),
        })
      );
    });
  });

  it('falls back when an aggregate sort names no aggregate field', async () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', p95_span_duration: 1234}]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'http.server': {data: SERIES, order: 0}},
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'aggregate',
        groupBy: ['span.op'],
        yAxes: ['p95(span.duration)'],
        sort: '-count_span_duration',
        statsPeriod: '7d',
        title: 'p95 by span op',
      },
    });

    const link = await screen.findByRole('link', {name: 'View Spans'});
    const {searchParams} = new URL(link.getAttribute('href')!, 'https://sentry.io');

    // Explore would reject it anyway, so leave it off rather than ship a param
    // that does nothing.
    expect(searchParams.get('aggregateSort')).toBeNull();

    // The events API is stricter still: an orderby that names no selected
    // column fails the request outright, so the table falls back to the
    // charted aggregate rather than showing an error where the link and the
    // chart both quietly degrade.
    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({sort: '-p95_span_duration'}),
        })
      );
    });
  });

  it('charts a grouped query as one series per top group', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', p95_span_duration: 1234}]},
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {
        'http.server': {data: SERIES, order: 0},
        'db.query': {data: SERIES, order: 1},
      },
    });

    renderEmbed({
      data: {
        query: 'span.op:http.server',
        mode: 'aggregate',
        groupBy: ['span.op'],
        yAxes: ['p95(span.duration)'],
        sort: '-p95_span_duration',
        statsPeriod: '24h',
        title: 'p95 by span op',
      },
    });

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();

    // The grouping column has to reach events-stats: `field` is what makes the
    // endpoint break the result into a series per group, and `topEvents` is
    // what caps how many come back. This is the split Explore's own chart
    // shows, and it lines the series up with the table's rows. The interval is
    // the one Explore's chart starts on for a day.
    await waitFor(() => {
      expect(statsRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/events-stats/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'spans',
            excludeOther: '1',
            field: ['span.op', 'p95(span.duration)'],
            interval: '5m',
            query: 'span.op:http.server',
            sort: '-p95_span_duration',
            statsPeriod: '24h',
            topEvents: '5',
            yAxis: ['p95(span.duration)'],
          }),
        })
      );
    });
  });

  it('ranks top groups by the table sort when it names an uncharted aggregate', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'span.op': 'http.server', count_span_duration: 12}]},
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {'http.server': {data: SERIES, order: 0}},
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'aggregate',
        groupBy: ['span.op'],
        // Grouping already spends a series per group, so only the first y-axis
        // is charted, while the table is sorted by the second.
        yAxes: ['count(span.duration)', 'p95(span.duration)'],
        sort: '-p95_span_duration',
        statsPeriod: '24h',
      },
    });

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();

    await waitFor(() => {
      expect(statsRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/events-stats/',
        expect.objectContaining({
          query: expect.objectContaining({
            field: ['span.op', 'count(span.duration)', 'p95(span.duration)'],
            sort: '-p95_span_duration',
            topEvents: '5',
            yAxis: ['count(span.duration)'],
          }),
        })
      );
    });
  });

  it('picks an interval that fits a window shorter than the default', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'db.name': 'primary', p95_span_duration: 80}]},
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {primary: {data: SERIES, order: 0}},
    });

    renderEmbed({
      data: {
        query: 'span.category:db',
        mode: 'aggregate',
        groupBy: ['db.name'],
        yAxes: ['p95(span.duration)'],
        start: '2024-01-01T10:00:00Z',
        end: '2024-01-01T10:03:00Z',
      },
    });

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();

    // With no interval, events-stats falls back to 15m for this range and
    // rejects it for being longer than the three minutes it covers.
    await waitFor(() => {
      expect(statsRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/events-stats/',
        expect.objectContaining({query: expect.objectContaining({interval: '1m'})})
      );
    });
  });

  it('renders a chart instead of a table when aggregate mode has no groupBy', async () => {
    const eventsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });

    renderEmbed({
      data: {
        query: 'span.op:http.server',
        mode: 'aggregate',
        yAxes: ['count(span.duration)'],
        statsPeriod: '1h',
        interval: '5m',
        title: 'Span count',
      },
    });

    expect(await screen.findByTestId('seer-chart-content')).toBeInTheDocument();
    expect(screen.getAllByLabelText('span.op:http.server').length).toBeGreaterThan(0);
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    // The table's own fetch is skipped entirely in chart-only mode.
    expect(eventsRequest).not.toHaveBeenCalled();

    await waitFor(() => {
      expect(statsRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/events-stats/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'spans',
            interval: '5m',
            query: 'span.op:http.server',
            statsPeriod: '1h',
            yAxis: ['count(span.duration)'],
          }),
        })
      );
    });

    const [, options] = statsRequest.mock.calls.at(-1)!;
    expect(options.query).not.toHaveProperty('topEvents');
  });

  it('formats sample cells with the type and unit the API reported', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            id: '1',
            'span.description': 'GET /api/checkout',
            'span.duration': 90,
            'span.self_time': 2.5,
            'http.response_content_length': 2048,
            failure_rate: 0.125,
          },
        ],
        meta: {
          fields: {
            'span.description': 'string',
            'span.duration': 'duration',
            'span.self_time': 'duration',
            'http.response_content_length': 'size',
            failure_rate: 'percentage',
          },
          units: {
            'span.duration': 'millisecond',
            'span.self_time': 'second',
            'http.response_content_length': 'byte',
          },
        },
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });

    renderEmbed({
      data: {
        query: '',
        mode: 'samples',
        fields: [
          'span.description',
          'span.duration',
          'span.self_time',
          'http.response_content_length',
          'failure_rate',
        ],
        statsPeriod: '24h',
      },
    });

    expect(await screen.findByText('GET /api/checkout')).toBeInTheDocument();
    expect(screen.getByText('90.00ms')).toBeInTheDocument();
    // The unit is the API's, not an assumed millisecond.
    expect(screen.getByText('2.50s')).toBeInTheDocument();
    expect(screen.getByText('2.05 kB')).toBeInTheDocument();
    expect(screen.getByText('12.5%')).toBeInTheDocument();
  });

  it('does not fetch data for an inline embed', () => {
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const statsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: {data: SERIES},
    });

    renderEmbed({data: {query: 'span.op:http.client', mode: 'samples'}, level: 'inline'});

    expect(screen.getByRole('link', {name: 'Span search'})).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
    expect(statsRequest).not.toHaveBeenCalled();
  });
});
