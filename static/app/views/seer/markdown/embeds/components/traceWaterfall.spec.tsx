import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  makeEAPSpan,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';
import {SeerMarkdown} from 'sentry/views/seer/markdown';

import {renderEmbed, renderEmbedMarkdown} from './resourceEmbedTestUtils';
import {TraceWaterfall} from './traceWaterfall';

describe('traceWaterfall embed', () => {
  const traceId = 'a1b2c3d4e5f678901234567890abcdef';
  const timestamp = '2026-08-25T16:37:12Z';

  const originalSearch = window.location.search;
  const originalResizeObserver = globalThis.ResizeObserver;

  afterEach(() => {
    window.history.replaceState({}, '', `/${originalSearch}`);
    globalThis.ResizeObserver = originalResizeObserver;
  });

  function mockTraceRequests(trace: TraceTree.EAPTrace = []) {
    const traceRequest = MockApiClient.addMockResponse({
      url: `/organizations/org-slug/trace/${traceId}/`,
      body: trace,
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
      await screen.findByText(/We couldn't find any spans for this trace/)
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

  it('does not show the expand and collapse all buttons', async () => {
    mockTraceRequests(
      makeEAPTrace([
        makeEAPSpan({
          event_id: 'root-transaction',
          description: 'root transaction',
          is_transaction: true,
        }),
      ])
    );

    renderEmbed({name: 'traceWaterfall', data: {traceId, timestamp}});

    expect(await screen.findByText('root transaction')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Expand All'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Collapse All'})).not.toBeInTheDocument();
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

  it('does not take focus from the host page when it scrolls to a span on load', async () => {
    // The virtualized list only renders rows once it has measured its container.
    globalThis.ResizeObserver = class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(target: Element) {
        setTimeout(() =>
          this.callback(
            [{target, contentRect: new DOMRect(0, 0, 1000, 400)} as ResizeObserverEntry],
            this as unknown as ResizeObserver
          )
        );
      }
      unobserve() {}
      disconnect() {}
    };

    const spanId = 'target-span';
    mockTraceRequests();
    MockApiClient.addMockResponse({
      url: `/organizations/org-slug/trace/${traceId}/`,
      body: makeEAPTrace([
        makeEAPSpan({
          event_id: 'root-span',
          description: 'root span',
          is_transaction: true,
          start_timestamp: 1,
          end_timestamp: 3,
          children: [
            makeEAPSpan({
              event_id: spanId,
              description: 'target span',
              start_timestamp: 2,
              end_timestamp: 3,
            }),
          ],
        }),
      ]),
    });
    MockApiClient.addMockResponse({
      url: `/projects/org-slug/project_slug/trace-items/${spanId}/`,
      body: {itemId: spanId, links: null, meta: {}, timestamp, attributes: []},
    });
    // Scrolling to the span also opens its lazy-loaded details, which fetch the span's average
    // duration once they mount.
    const avgDurationRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      match: [MockApiClient.matchQuery({field: ['avg(span.duration)']})],
      body: {data: []},
    });

    render(
      <Fragment>
        <input aria-label="Comment" />
        <SeerMarkdown
          raw={`{% traceWaterfall %}${JSON.stringify({traceId, timestamp, spanId})}{% /traceWaterfall %}`}
        />
      </Fragment>
    );
    const input = screen.getByRole('textbox', {name: 'Comment'});
    input.focus();

    const targetRow = (await screen.findByText('target span')).closest('.TraceRow');
    await waitFor(() => expect(targetRow).toHaveAttribute('tabindex', '0'));
    await waitFor(() => expect(avgDurationRequest).toHaveBeenCalled());
    expect(input).toHaveFocus();
  });

  it('does not seed the embed search box from the host page query string', async () => {
    // The embed is rendered inside another page (a Seer response), so the surrounding page's
    // `?search=`/`?node=` must not steer it.
    window.history.replaceState({}, '', '/?search=http.client&node=span-hostspan');
    mockTraceRequests();

    renderEmbed({name: 'traceWaterfall', data: {traceId, timestamp}});

    expect(await screen.findByPlaceholderText('Search in trace')).toHaveValue('');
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
