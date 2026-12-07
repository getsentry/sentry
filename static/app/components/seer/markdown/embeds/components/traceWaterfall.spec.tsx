import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {SeerMarkdown} from 'sentry/components/seer/markdown';

import {renderEmbed, renderEmbedMarkdown} from './resourceEmbedTestUtils';
import {TraceWaterfall} from './traceWaterfall';

describe('traceWaterfall embed', () => {
  const traceId = 'a1b2c3d4e5f678901234567890abcdef';
  const timestamp = '2026-08-25T16:37:12Z';

  const originalSearch = window.location.search;

  afterEach(() => {
    window.history.replaceState({}, '', `/${originalSearch}`);
  });

  function mockTraceRequests() {
    const traceRequest = MockApiClient.addMockResponse({
      url: `/organizations/org-slug/trace/${traceId}/`,
      body: [],
    });
    const metaRequest = MockApiClient.addMockResponse({
      url: `/organizations/org-slug/trace-meta/${traceId}/`,
      body: {
        errorsCount: 0,
        logsCount: 0,
        metricsCount: 0,
        performanceIssuesCount: 0,
        spansCount: 0,
        spansCountMap: {},
        uptimeCount: 0,
      },
    });

    return {traceRequest, metaRequest};
  }

  it('renders the trace waterfall', async () => {
    const {traceRequest, metaRequest} = mockTraceRequests();

    renderEmbed({name: 'traceWaterfall', data: {traceId, timestamp}});

    expect(
      await screen.findByText(
        /We couldn't find any spans for this trace/,
        {},
        {timeout: 10_000}
      )
    ).toBeInTheDocument();
    // The block's name is the collapse toggle; the link out is a separate target.
    expect(screen.getByRole('button', {name: 'Trace a1b2c3d4'})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'View Trace'})).toHaveAttribute(
      'href',
      expect.stringContaining(`/explore/traces/trace/${traceId}/`)
    );
    await waitFor(() => {
      expect(traceRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({
            referrer: 'api.seer.trace-waterfall-embed',
            timestamp: String(Date.parse(timestamp) / 1000),
          }),
        })
      );
      expect(metaRequest).toHaveBeenCalled();
    });
  });

  it('requests web vitals from trace metrics when flagged', async () => {
    mockTraceRequests();
    const metricsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      match: [MockApiClient.matchQuery({dataset: 'tracemetrics'})],
      body: {data: []},
    });

    render(
      <SeerMarkdown
        raw={`{% traceWaterfall %}${JSON.stringify({traceId, timestamp})}{% /traceWaterfall %}`}
      />,
      {
        organization: OrganizationFixture({
          features: ['dashboards-web-vitals-trace-metrics'],
        }),
      }
    );

    await waitFor(() => expect(metricsRequest).toHaveBeenCalled());

    expect(metricsRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/events/',
      expect.objectContaining({
        query: expect.objectContaining({
          query: expect.stringContaining(`trace:${traceId}`),
        }),
      })
    );
  });

  it('does not let the host page query string steer the trace fetch', async () => {
    // `useTrace`/`useTraceMeta` parse `location.search` themselves, so opting the waterfall out of
    // URL sync is not enough — the fetches need their own opt-out or the host page's event and
    // window params ride along.
    window.history.replaceState(
      {},
      '',
      '/?eventId=hosteventid&node=span-hostspan&limit=5&statsPeriod=90d'
    );
    const {traceRequest} = mockTraceRequests();

    renderEmbed({name: 'traceWaterfall', data: {traceId}});

    await waitFor(() => {
      expect(traceRequest).toHaveBeenCalled();
    });

    expect(traceRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.not.objectContaining({targetId: 'hosteventid'}),
      })
    );
    expect(traceRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.not.objectContaining({limit: 5})})
    );
    expect(traceRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.not.objectContaining({statsPeriod: '90d'})})
    );
  });

  it('ignores a host page timestamp when the embed carries none', async () => {
    window.history.replaceState({}, '', '/?timestamp=1111111111');
    const {traceRequest} = mockTraceRequests();

    renderEmbed({name: 'traceWaterfall', data: {traceId}});

    await waitFor(() => {
      expect(traceRequest).toHaveBeenCalled();
    });

    expect(traceRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.not.objectContaining({timestamp: '1111111111'}),
      })
    );
  });

  it('does not seed the embed search box from the host page query string', async () => {
    // The embed is rendered inside another page (a Seer response), so the surrounding page's
    // `?search=`/`?node=` must not steer it.
    window.history.replaceState({}, '', '/?search=http.client&node=span-hostspan');
    mockTraceRequests();

    renderEmbed({name: 'traceWaterfall', data: {traceId, timestamp}});

    expect(
      await screen.findByPlaceholderText('Search in trace', {}, {timeout: 10_000})
    ).toHaveValue('');
  });
});

describe('traceWaterfall embed at the markdown level', () => {
  it('falls back to the trace link, since a span tree has no text form', () => {
    const markdown = renderEmbedMarkdown(TraceWaterfall, 'traceWaterfall', {
      traceId: 'a1b2c3d4e5f678901234567890abcdef',
      timestamp: '2026-08-25T16:37:12Z',
    });

    expect(markdown).toContain('[Trace a1b2c3d4]');
    expect(markdown).toContain('/traces/trace/a1b2c3d4e5f678901234567890abcdef/');
  });
});
