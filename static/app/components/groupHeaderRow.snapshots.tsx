import {MemoryRouter} from 'react-router';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import type {LinkProps} from '@sentry/scraps/link';
import {LinkBehaviorContextProvider} from '@sentry/scraps/link';

import {EventOrGroupType} from 'sentry/types/event';
import {type Group, GroupStatus} from 'sentry/types/group';
import {OrganizationContext} from 'sentry/utils/organizationContext';

// SSR snapshots run in Node without jsdom or the page filter store.
// oxlint-disable-next-line @sentry/scraps/no-restricted-module-mocks
jest.mock('sentry/components/pageFilters/usePageFilters', () => ({
  usePageFilters: () => ({
    selection: {datetime: {}, environments: [], projects: []},
    isReady: true,
  }),
}));
jest.mock('@tanstack/react-query', () => ({
  useQueryClient: () => ({prefetchQuery: () => Promise.resolve()}),
}));
jest.mock('@tanstack/react-pacer', () => ({
  useDebouncer: () => ({maybeExecute: () => {}, cancel: () => {}}),
}));
jest.mock('@react-aria/interactions', () => ({useHover: () => ({hoverProps: {}})}));
jest.mock('sentry/components/errorBoundary', () => ({
  ErrorBoundary: ({children}: {children: React.ReactNode}) => children,
}));
jest.mock('sentry/components/groupPreviewTooltip', () => ({
  GroupPreviewTooltip: ({children}: {children: React.ReactNode}) => children,
}));

import {GroupHeaderRow} from './groupHeaderRow';

const organization = OrganizationFixture();

function SsrLink({to, children}: LinkProps) {
  return <a href={typeof to === 'string' ? to : '#'}>{children}</a>;
}

const ssrLinkBehavior = {component: SsrLink, behavior: (props: LinkProps) => props};

const project = ProjectFixture({slug: 'javascript', platform: 'javascript'});

const defaultGroup = GroupFixture({
  id: '1337',
  title: 'RequestError: GET /issues/ 404',
  metadata: {function: 'fetchData', type: 'RequestError'},
  culprit: 'fetchData(app/components/group/suggestedOwners)',
  type: EventOrGroupType.ERROR,
  level: 'error',
  project,
});

const bookmarkedGroup = GroupFixture({...defaultGroup, isBookmarked: true});

const resolvedGroup = GroupFixture({
  id: '1337',
  title: 'RequestError: GET /issues/ 404',
  metadata: {function: 'fetchData', type: 'RequestError'},
  culprit: 'fetchData(app/components/group/suggestedOwners)',
  type: EventOrGroupType.ERROR,
  level: 'error',
  project,
  status: GroupStatus.RESOLVED,
});

function renderGroup(group: Group) {
  return (
    <MemoryRouter>
      <LinkBehaviorContextProvider value={ssrLinkBehavior}>
        <OrganizationContext value={organization}>
          <div style={{padding: 8, width: 600}}>
            <GroupHeaderRow data={group} />
          </div>
        </OrganizationContext>
      </LinkBehaviorContextProvider>
    </MemoryRouter>
  );
}

describe('GroupHeaderRow', () => {
  it.snapshot('default', () => renderGroup(defaultGroup));
  it.snapshot('bookmarked', () => renderGroup(bookmarkedGroup));
  it.snapshot('resolved', () => renderGroup(resolvedGroup));
});
