import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {TracesTable} from './tracesTable';

const COST = 'sum_if(`!gen_ai.operation.type:agent`,gen_ai.cost.total_tokens)';
const TRACE_ID = 'a'.repeat(32);

describe('TracesTable', () => {
  function mockTraceRequests({pageLinks}: {pageLinks?: string} = {}) {
    // Finds the traces on the page, reading only the sorted column
    const traceIdsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{trace: TRACE_ID}]},
      headers: pageLinks ? {Link: pageLinks} : undefined,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
    });
    // Loads the totals of those traces
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            trace: TRACE_ID,
            'any(transaction)': 'POST /api/chat',
            'min(timestamp)': 1_700_000_000,
            'equation|max(precise.finish_ts) - min(precise.start_ts)': 5,
            [COST]: 1.25,
          },
        ],
      },
      match: [
        MockApiClient.matchQuery({
          query: `(has:gen_ai.operation.type) trace:["${TRACE_ID}"]`,
          sampling: 'HIGHEST_ACCURACY',
        }),
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{trace: TRACE_ID, 'gen_ai.agent.name': 'support-bot'}]},
      match: [(_url, options) => options.query?.field.includes('gen_ai.agent.name')],
    });
    return traceIdsRequest;
  }

  it('links to Agent Activity with the same project, environment, and time filters as the table', async () => {
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({
        projects: [1, 2],
        environments: ['prod', 'test'],
        datetime: {start: null, end: null, period: '7d', utc: null},
      })
    );
    mockTraceRequests();
    render(<TracesTable agentFilterMode="page-agent" />);

    const link = await screen.findByRole<HTMLAnchorElement>('link', {
      name: TRACE_ID.slice(0, 8),
    });
    const {searchParams} = new URL(link.href);
    expect(searchParams.getAll('project')).toEqual(['1', '2']);
    expect(searchParams.getAll('environment')).toEqual(['prod', 'test']);
    expect(searchParams.get('statsPeriod')).toBe('7d');
    expect(searchParams.get('tab')).toBe('ai-spans');
  });

  it('shows the number of matching traces next to the pagination', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    mockTraceRequests({
      pageLinks: '<https://example.com/>; rel="next"; results="true"; cursor="0:20:0"',
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'count_unique(trace)': 1234}]},
      match: [
        MockApiClient.matchQuery({
          field: ['count_unique(trace)'],
          query: 'has:gen_ai.operation.type',
        }),
      ],
    });

    render(<TracesTable agentFilterMode="page-agent" />, {
      organization: OrganizationFixture({features: ['agents-table-counts']}),
      initialRouterConfig: {location: {pathname: '/', query: {tableCursor: '0:10:0'}}},
    });

    expect(await screen.findByText('11-11 of 1,234')).toBeInTheDocument();
  });

  it('sorts all traces from the column headers and returns to the first page', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    const traceIdsRequest = mockTraceRequests();
    const expectLastSort = (sort: string, field: string[]) =>
      waitFor(() =>
        expect(traceIdsRequest).toHaveBeenLastCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({field, sort: [sort, 'trace']}),
          })
        )
      );

    const {router} = render(<TracesTable agentFilterMode="page-agent" />, {
      initialRouterConfig: {location: {pathname: '/', query: {tableCursor: '0:10:0'}}},
    });

    expect(await screen.findByText('support-bot')).toBeInTheDocument();
    expect(screen.getByText('5.00s')).toBeInTheDocument();
    expect(screen.getByText('$1.25')).toBeInTheDocument();
    await expectLastSort('-min(timestamp)', ['trace', 'min(timestamp)']);

    await userEvent.click(screen.getByRole('button', {name: 'Total Cost'}));
    await expectLastSort(`-${COST}`, ['trace', 'min(timestamp)', COST]);
    expect(router.location.query).toEqual({tracesSort: '-totalCost'});

    await userEvent.click(screen.getByRole('button', {name: 'Total Cost'}));
    await expectLastSort(COST, ['trace', 'min(timestamp)', COST]);
  });
});
