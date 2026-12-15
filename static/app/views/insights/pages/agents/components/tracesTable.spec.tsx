import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {TracesTable} from './tracesTable';

const COST = 'sum_if(`!gen_ai.operation.type:agent`,gen_ai.cost.total_tokens)';
const isTracesRequest = (_url: string, options: {query?: Record<string, any>}) =>
  options.query?.field.includes('any(transaction)');

describe('TracesTable', () => {
  it('sorts all traces from the column headers and returns to the first page', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    const tracesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            trace: 'a'.repeat(32),
            'any(transaction)': 'POST /api/chat',
            'min(precise.start_ts)': 1_700_000_000,
            'equation|max(precise.finish_ts) - min(precise.start_ts)': 5,
            [COST]: 1.25,
          },
        ],
      },
      match: [isTracesRequest],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{trace: 'a'.repeat(32), 'gen_ai.agent.name': 'support-bot'}]},
      match: [(url, options) => !isTracesRequest(url, options)],
    });
    const expectLastSort = (sort: string) =>
      waitFor(() =>
        expect(tracesRequest).toHaveBeenLastCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({sort: [sort, 'trace']}),
          })
        )
      );

    const {router} = render(<TracesTable agentFilterMode="page-agent" />, {
      initialRouterConfig: {location: {pathname: '/', query: {tableCursor: '0:10:0'}}},
    });

    expect(await screen.findByText('support-bot')).toBeInTheDocument();
    expect(screen.getByText('5.00s')).toBeInTheDocument();
    expect(screen.getByText('$1.25')).toBeInTheDocument();
    await expectLastSort('-min(precise.start_ts)');

    await userEvent.click(screen.getByRole('button', {name: 'Total Cost'}));
    await expectLastSort(`-${COST}`);
    expect(router.location.query).toEqual({tracesSort: '-totalCost'});

    await userEvent.click(screen.getByRole('button', {name: 'Total Cost'}));
    await expectLastSort(COST);
  });
});
