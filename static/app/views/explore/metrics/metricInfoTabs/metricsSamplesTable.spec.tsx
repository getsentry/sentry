import {render, screen, within} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {MockMetricQueryParamsContext} from 'sentry/views/explore/metrics/hooks/testUtils';

import {MetricsSamplesTable} from './metricsSamplesTable';

const EVENTS_URL = '/organizations/org-slug/events/';
const TRACE_ID = 'd69fd9689d307cc90b8b93242dc93b3e';
const ONLY_TRACED_FILTER = '( has:sentry.span_id OR !origin:auto.otlp.metrics )';

function makeRow(overrides: Record<string, unknown>) {
  return {
    id: '01a2c7723d4f7b619c82386735ffe48c',
    'project.id': 1,
    trace: '401ef227e710442a8ad8d882ead60775',
    span_id: null,
    'sentry.span_id': null,
    'metric.name': 'http.requests',
    'metric.type': 'counter',
    timestamp: '2026-12-30T14:54:42+00:00',
    value: 3,
    origin: 'auto.otlp.metrics',
    ...overrides,
  };
}

describe('MetricsSamplesTable', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.onInitializeUrlState({
      projects: [1],
      environments: [],
      datetime: {start: null, end: null, period: '1h', utc: null},
    });
  });

  it('only shows OTLP samples with a trace if there are any', async () => {
    MockApiClient.addMockResponse({
      url: EVENTS_URL,
      body: {data: [makeRow({})], meta: {fields: {}, units: {}}},
    });
    MockApiClient.addMockResponse({
      url: EVENTS_URL,
      match: [
        MockApiClient.matchQuery({
          query: `metric.name:http.requests metric.type:[counter,exemplar] ${ONLY_TRACED_FILTER}`,
        }),
      ],
      body: {
        data: [
          makeRow({
            'metric.type': 'exemplar',
            trace: TRACE_ID,
            'sentry.span_id': '79163aeb51911588',
            value: 1,
          }),
        ],
        meta: {fields: {}, units: {}},
      },
    });

    render(
      <MetricsSamplesTable traceMetric={{name: 'http.requests', type: 'counter'}} />,
      {additionalWrapper: MockMetricQueryParamsContext}
    );

    expect(await screen.findByRole('link', {name: 'd69fd968'})).toHaveAttribute(
      'href',
      expect.stringContaining(TRACE_ID)
    );
    expect(screen.queryByText('No trace')).not.toBeInTheDocument();
  });

  it('falls back to the data points of a counter without exemplars', async () => {
    MockApiClient.addMockResponse({
      url: EVENTS_URL,
      body: {data: [makeRow({value: 30})], meta: {fields: {}, units: {}}},
    });
    MockApiClient.addMockResponse({
      url: EVENTS_URL,
      match: [
        MockApiClient.matchQuery({
          query: `metric.name:http.requests metric.type:[counter,exemplar] ${ONLY_TRACED_FILTER}`,
        }),
      ],
      body: {data: [], meta: {fields: {}, units: {}}},
    });

    render(
      <MetricsSamplesTable traceMetric={{name: 'http.requests', type: 'counter'}} />,
      {additionalWrapper: MockMetricQueryParamsContext}
    );

    const row = (await screen.findByText('No trace')).closest<HTMLElement>(
      '[role="row"]'
    )!;
    expect(within(row).getByText('30')).toBeInTheDocument();
  });

  it('only queries the exemplars of a histogram', async () => {
    const eventsRequest = MockApiClient.addMockResponse({
      url: EVENTS_URL,
      body: {data: [], meta: {fields: {}, units: {}}},
    });

    render(
      <MetricsSamplesTable traceMetric={{name: 'http.requests', type: 'histogram'}} />,
      {additionalWrapper: MockMetricQueryParamsContext}
    );

    expect(await screen.findByText('No samples found')).toBeInTheDocument();
    expect(eventsRequest).toHaveBeenCalledTimes(1);
    expect(eventsRequest).toHaveBeenCalledWith(
      EVENTS_URL,
      expect.objectContaining({
        query: expect.objectContaining({
          query: 'metric.name:http.requests metric.type:exemplar',
        }),
      })
    );
  });

  it('links samples sent by a Sentry SDK outside of a span', async () => {
    MockApiClient.addMockResponse({
      url: EVENTS_URL,
      body: {
        data: [makeRow({trace: TRACE_ID, origin: null})],
        meta: {fields: {}, units: {}},
      },
    });

    render(
      <MetricsSamplesTable
        traceMetric={{name: 'http.requests', type: 'counter', unit: 'none'}}
      />,
      {additionalWrapper: MockMetricQueryParamsContext}
    );

    expect(await screen.findByRole('link', {name: 'd69fd968'})).toBeInTheDocument();
    expect(screen.queryByText('No trace')).not.toBeInTheDocument();
  });
});
