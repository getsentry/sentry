import {createMemoryRouter, RouterProvider} from 'react-router';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {Container} from '@sentry/scraps/layout';

import {OrganizationContext} from 'sentry/utils/organizationContext';

// oxlint-disable-next-line @sentry/scraps/no-restricted-module-mocks
jest.mock('sentry/components/pageFilters/usePageFilters', () => ({
  usePageFilters: () => ({
    selection: {
      datetime: {period: '24h', start: null, end: null, utc: null},
      environments: [],
      projects: [],
    },
    isReady: true,
  }),
}));
// oxlint-disable-next-line @sentry/scraps/no-restricted-module-mocks
jest.mock('sentry/utils/useProjects', () => ({
  useProjects: () => ({projects: mockProjects, initiallyLoaded: true}),
}));

import {WidgetBuilderFilterBar} from './filtersBar';

const organization = OrganizationFixture();
const mockProjects = [
  ProjectFixture({id: '1', slug: 'frontend', isMember: true}),
  ProjectFixture({id: '2', slug: 'backend', isMember: true}),
];

function filterBar(width: number, releases: string[]) {
  return (
    <QueryClientProvider
      client={new QueryClient({defaultOptions: {queries: {gcTime: Infinity}}})}
    >
      <OrganizationContext value={organization}>
        <RouterProvider
          router={createMemoryRouter([
            {
              path: '/',
              element: (
                <Container width={`${width}px`} padding="md">
                  <WidgetBuilderFilterBar releases={releases} />
                </Container>
              ),
            },
          ])}
        />
      </OrganizationContext>
    </QueryClientProvider>
  );
}

describe('WidgetBuilderFilterBar', () => {
  it.snapshot.each([240, 330, 600])('width-%s', width => filterBar(width, []));

  it.snapshot.each([180, 240, 600])('width-%s-long-release', width =>
    filterBar(width, ['frontend@25.12.0+0a1b2c3d4e5f6a7b8c9d'])
  );
});
