import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {TracesTable} from './tracesTable';

it('links to Agent Activity with the same project, environment, and time filters as the table', async () => {
  PageFiltersStore.onInitializeUrlState(
    PageFiltersFixture({
      projects: [1, 2],
      environments: ['prod', 'test'],
      datetime: {start: null, end: null, period: '7d', utc: null},
    })
  );
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/traces/',
    body: {data: [{trace: '123456789abcdef0', start: 1740000000000, duration: 100}]},
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/events/',
    body: {data: [], meta: {dataScanned: 'full'}},
  });
  render(<TracesTable agentFilterMode="page-agent" />);

  const link = await screen.findByRole<HTMLAnchorElement>('link', {name: '12345678'});
  const {searchParams} = new URL(link.href);
  expect(searchParams.getAll('project')).toEqual(['1', '2']);
  expect(searchParams.getAll('environment')).toEqual(['prod', 'test']);
  expect(searchParams.get('statsPeriod')).toBe('7d');
  expect(searchParams.get('tab')).toBe('ai-spans');
});
