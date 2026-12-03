import {act, cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {TransactionSearchQueryBuilder} from './transactionSearchQueryBuilder';

describe('TransactionSearchQueryBuilder', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState({
      projects: [1],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/recent-searches/'});
  });

  afterEach(() => {
    cleanup();
    MockApiClient.clearMockResponses();
    PageFiltersStore.reset();
  });

  it('suggests custom tag keys and their transaction values for the selected filters', async () => {
    const tagKeysRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/tags/',
      body: [{key: 'custom.region', name: 'custom.region'}],
    });
    const tagValuesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/tags/custom.region/values/',
      body: [{name: 'us-east', value: 'us-east'}],
    });

    render(<TransactionSearchQueryBuilder initialQuery="" searchSource="test" />);

    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.keyboard('custom.region');
    await userEvent.click(await screen.findByRole('option', {name: 'custom.region'}));
    expect(await screen.findByRole('option', {name: 'us-east'})).toBeInTheDocument();
    expect(tagKeysRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/tags/',
      expect.objectContaining({
        query: expect.objectContaining({
          project: ['1'],
          statsPeriod: '14d',
          use_cache: '1',
        }),
      })
    );
    expect(tagValuesRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/tags/custom.region/values/',
      expect.objectContaining({
        query: {
          project: ['1'],
          statsPeriod: '14d',
          includeTransactions: '1',
          sort: '-count',
        },
      })
    );
  });

  it('uses cached tag keys when returning to a previously selected project', async () => {
    const firstProjectRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/tags/',
      body: [{key: 'custom.region', name: 'custom.region'}],
      match: [MockApiClient.matchQuery({project: ['1']})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/tags/',
      body: [{key: 'custom.team', name: 'custom.team'}],
      match: [MockApiClient.matchQuery({project: ['2']})],
    });

    render(<TransactionSearchQueryBuilder initialQuery="" searchSource="test" />);

    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.keyboard('custom.');
    expect(
      await screen.findByRole('option', {name: 'custom.region'})
    ).toBeInTheDocument();

    act(() => PageFiltersStore.updateProjects([2], null));
    expect(await screen.findByRole('option', {name: 'custom.team'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'custom.region'})).not.toBeInTheDocument();

    act(() => PageFiltersStore.updateProjects([1], null));
    expect(
      await screen.findByRole('option', {name: 'custom.region'})
    ).toBeInTheDocument();
    expect(firstProjectRequest).toHaveBeenCalledTimes(1);
  });

  it('reports a tag loading failure and still suggests built-in fields', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/tags/',
      statusCode: 403,
    });

    render(<TransactionSearchQueryBuilder initialQuery="" searchSource="test" />);

    expect(await screen.findByText('Unable to load tags')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.keyboard('request.method');
    expect(
      await screen.findByRole('option', {name: 'request.method'})
    ).toBeInTheDocument();
  });
});
