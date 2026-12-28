import {OrganizationFixture} from 'sentry-fixture/organization';
import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {DEFAULT_HEALTH_MARKERS, markerRateField} from './api';
import {SessionsChart} from './sessionsChart';

const organization = OrganizationFixture({features: ['sessions-v2']});
const base = `/organizations/${organization.slug}`;

const META = {valueType: 'percentage', valueUnit: null, interval: 3_600_000} as const;

describe('SessionsChart', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
    // The classifiers whose rates can be charted come with the health markers.
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: DEFAULT_HEALTH_MARKERS,
    });
  });

  it('plots a selected marker beside healthy sessions', async () => {
    const crashed = DEFAULT_HEALTH_MARKERS[0]!;
    const request = MockApiClient.addMockResponse({
      url: `${base}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({yAxis: 'healthy_rate()', meta: META}),
          TimeSeriesFixture({yAxis: markerRateField(crashed.query), meta: META}),
        ],
      },
    });
    render(
      <SessionsChart query="release:1.0" visualize="healthy_rate()" marker={crashed} />,
      {organization}
    );

    expect(await screen.findByText('with Crashed')).toBeInTheDocument();
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `${base}/events-timeseries/`,
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'sessions',
            yAxis: ['healthy_rate()', markerRateField(crashed.query)],
            query: 'release:1.0',
            interval: '30m',
          }),
        })
      )
    );
  });

  it('asks for top groups in one request with three-hour buckets over a week', async () => {
    const request = MockApiClient.addMockResponse({
      url: `${base}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({
            yAxis: 'healthy_rate()',
            groupBy: [{key: 'os.name', value: 'Windows'}],
            meta: {...META, isOther: false, order: 0},
          }),
          TimeSeriesFixture({
            yAxis: 'healthy_rate()',
            groupBy: null,
            meta: {...META, isOther: true, order: 1},
          }),
        ],
      },
    });
    render(
      <SessionsChart
        query="release:1.0"
        visualize="healthy_rate()"
        groupBy={['os.name']}
      />,
      {organization}
    );

    expect(await screen.findByText('by os.name')).toBeInTheDocument();
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `${base}/events-timeseries/`,
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'sessions',
            yAxis: ['healthy_rate()'],
            query: 'release:1.0',
            groupBy: ['os.name'],
            topEvents: 5,
            sort: '-count_unique(session.id)',
            interval: '3h',
          }),
        })
      )
    );
    expect(request).toHaveBeenCalledTimes(1);
    // The top group is plotted; the rest of the sessions are not a cohort.
    expect(await screen.findByText('Windows')).toBeInTheDocument();
  });
});

describe('SessionsChart classifier rates', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {period: '24h', start: null, end: null, utc: null},
    });
    MockApiClient.clearMockResponses();
  });

  it('plots each classifier rate, badged when local rules decided it', async () => {
    MockApiClient.addMockResponse({
      url: `${base}/sessions-v2/health-markers/`,
      body: [
        ...DEFAULT_HEALTH_MARKERS,
        {
          ...DEFAULT_HEALTH_MARKERS[0]!,
          id: 'classifier:agent_not_helpful',
          name: 'Agent not helpful',
          query: 'classifier.agent_not_helpful:true',
          source: 'classifier',
          model: 'local-rules',
        },
      ],
    });
    const request = MockApiClient.addMockResponse({
      url: `${base}/events-timeseries/`,
      body: {
        timeSeries: [
          TimeSeriesFixture({yAxis: 'classifier_rate(agent_not_helpful)', meta: META}),
        ],
      },
    });

    render(<SessionsChart query="" visualize="classifier_rates" />, {organization});

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        `${base}/events-timeseries/`,
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'sessions',
            yAxis: ['classifier_rate(agent_not_helpful)'],
          }),
        })
      )
    );
    expect(await screen.findByTestId('local-rules-badge')).toBeInTheDocument();
  });
});
