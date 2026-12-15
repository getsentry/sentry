import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {TracesTable} from './tracesTable';

const COST = 'sum_if(`!gen_ai.operation.type:agent`,gen_ai.cost.total_tokens)';
const TRACE_ID = 'a'.repeat(32);

describe('TracesTable', () => {
  it('sorts all traces from the column headers and returns to the first page', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    // Finds the traces on the page, reading only the sorted column
    const traceIdsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{trace: TRACE_ID}]},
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
