import {SEARCH_LINK__TYPE} from '@sentry/conventions/attributes/search';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ThemeFixture} from 'sentry-fixture/theme';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {TraceItemResponseLink} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {
  makeEAPSpan,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import {TraceSpanLinks} from './traceSpanLinks';

const TRACE_ID = '7b059916d0f54ac4a4c8e0b1f2d3a4b5';

describe('TraceSpanLinks', () => {
  const organization = OrganizationFixture();
  const location = LocationFixture({
    query: {
      project: ['1', '2'],
      environment: ['test', 'prod'],
      pageStart: '2026-01-01T00:00:00.000',
      pageEnd: '2026-01-02T00:00:00.000',
      node: 'span-old',
    },
  });
  const theme = ThemeFixture();
  const node = new EapSpanNode(null, makeEAPSpan({event_id: 'span-id'}), {organization});

  beforeEach(() => {
    // The section saves its collapse state.
    localStorage.clear();
  });

  function makeLink(
    spanId: string,
    {linkType, sampled}: {linkType?: string; sampled?: boolean} = {}
  ): TraceItemResponseLink {
    return {
      itemId: spanId,
      // The trace id starts with zeros, so its short form differs from the span id.
      traceId: `0000${spanId}000000000000`,
      sampled,
      attributes: linkType
        ? [{name: SEARCH_LINK__TYPE, type: 'str', value: linkType}]
        : undefined,
    };
  }

  async function renderLinks(links: TraceItemResponseLink[]) {
    render(
      <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
        <TraceSpanLinks
          links={links}
          location={location}
          node={node}
          onTabScrollToNode={jest.fn()}
          organization={organization}
          theme={theme}
          traceId={TRACE_ID}
        />
      </TraceStateProvider>
    );
    // The section is collapsed by default.
    await userEvent.click(screen.getByRole('button', {name: /^Links/}));
  }

  it('links to the waterfall with the current filters and only the requested span', async () => {
    const link = makeLink('aaaaaaaaaaaaaaaa');
    await renderLinks([link]);

    const trace = screen.getByRole<HTMLAnchorElement>('link', {name: '0000aaaa'});
    const span = screen.getByRole<HTMLAnchorElement>('link', {name: 'aaaaaaaa'});
    for (const {href} of [trace, span]) {
      const {pathname, searchParams} = new URL(href);
      expect(pathname).toContain('/trace/' + link.traceId + '/');
      expect(searchParams.getAll('project')).toEqual(['1', '2']);
      expect(searchParams.getAll('environment')).toEqual(['test', 'prod']);
      expect(searchParams.get('pageStart')).toBe('2026-01-01T00:00:00.000');
      expect(searchParams.get('pageEnd')).toBe('2026-01-02T00:00:00.000');
      expect(searchParams.has('statsPeriod')).toBe(false);
      expect(searchParams.get('tab')).toBe('waterfall');
    }
    expect(new URL(trace.href).searchParams.has('node')).toBe(false);
    expect(new URL(span.href).searchParams.getAll('node')).toEqual([
      'span-' + link.itemId,
    ]);
  });

  it('scrolls to a linked span in the open trace without navigating', async () => {
    const link = {...makeLink('aaaaaaaaaaaaaaaa'), traceId: TRACE_ID};
    const tree = TraceTree.FromTrace(
      makeEAPTrace([makeEAPSpan({event_id: link.itemId, is_transaction: true})]),
      {organization, replay: null}
    );
    const onTabScrollToNode = jest.fn();
    const {router} = render(
      <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
        <TraceSpanLinks
          links={[link]}
          location={location}
          node={node}
          onTabScrollToNode={onTabScrollToNode}
          organization={organization}
          theme={theme}
          traceId={TRACE_ID}
          tree={tree}
        />
      </TraceStateProvider>
    );
    const initialLocation = router.location;
    await userEvent.click(screen.getByRole('button', {name: /^Links/}));
    await userEvent.click(screen.getByRole('link', {name: 'aaaaaaaa'}));

    expect(onTabScrollToNode).toHaveBeenCalledWith(
      expect.objectContaining({id: link.itemId})
    );
    expect(router.location).toEqual(initialLocation);
  });

  it('gives each link its own group, named after its link type', async () => {
    await renderLinks([
      makeLink('aaaaaaaaaaaaaaaa', {linkType: 'previous_trace'}),
      makeLink('bbbbbbbbbbbbbbbb', {linkType: 'cache_origin'}),
      makeLink('cccccccccccccccc'),
      makeLink('dddddddddddddddd', {linkType: 'cache_origin'}),
    ]);

    // Group names and short span ids, in the order they render. A repeated
    // link type gets a counter, so the tree does not merge the two groups.
    const groupNamesAndSpanIds = screen
      .getAllByText(/^(previous_trace|cache_origin( \(\d\))?|link|[a-d]{8})$/)
      .map(element => element.textContent);
    expect(groupNamesAndSpanIds).toEqual([
      'previous_trace',
      'aaaaaaaa',
      'cache_origin (1)',
      'bbbbbbbb',
      'link',
      'cccccccc',
      'cache_origin (2)',
      'dddddddd',
    ]);
  });

  // Ingest stores the deprecated `sentry.link.type`, newer SDKs send `link.type`.
  it.each(['link.type', 'sentry.link.type'])(
    'names the group after %s and does not repeat it as an attribute',
    async key => {
      await renderLinks([
        {
          itemId: 'aaaaaaaaaaaaaaaa',
          traceId: '0000aaaaaaaaaaaaaaaa000000000000',
          attributes: [
            {name: key, type: 'str', value: 'previous_trace'},
            {name: 'custom', type: 'str', value: 'kept'},
          ],
        },
      ]);

      expect(screen.getByText('previous_trace')).toBeInTheDocument();
      expect(screen.getByText('kept')).toBeInTheDocument();
      expect(screen.queryByText('type')).not.toBeInTheDocument();
    }
  );

  it('shows the sampled row when a link is not sampled', async () => {
    await renderLinks([makeLink('aaaaaaaaaaaaaaaa', {sampled: false})]);

    expect(screen.getByText('sampled')).toBeInTheDocument();
    expect(screen.getByText('false')).toBeInTheDocument();
  });
});
