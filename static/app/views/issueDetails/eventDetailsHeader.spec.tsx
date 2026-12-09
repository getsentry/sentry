import {EventFixture} from 'sentry-fixture/event';
import {EventsStatsFixture} from 'sentry-fixture/events';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {TagsFixture} from 'sentry-fixture/tags';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {IssueCategory, IssueType} from 'sentry/types/group';

import {EventDetailsHeader} from './eventDetailsHeader';
import {GroupDataContextProvider} from './groupDataContext';

describe('EventDetailsHeader', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({
    environments: ['production', 'staging', 'development'],
  });
  const group = GroupFixture({
    // first seen 19 days ago
    firstSeen: new Date(Date.now() - 19 * 24 * 60 * 60 * 1000).toISOString(),
  });
  const event = EventFixture({id: 'event-id', occurrence: {evidenceData: {}}});

  const defaultProps = {group, event, project};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/flags/logs/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/tags/`,
      body: TagsFixture(),
      method: 'GET',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/stats/`,
      body: [],
    });
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [],
      environments: [],
      datetime: {start: null, end: null, period: '14d', utc: null},
    });
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      body: [project],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {'count()': EventsStatsFixture(), 'count_unique(user)': EventsStatsFixture()},
      method: 'GET',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{'count_unique(user)': 21}]},
    });
  });

  it('renders filters alongside the graph', async () => {
    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <EventDetailsHeader {...defaultProps} />
      </GroupDataContextProvider>,
      {organization}
    );
    await waitFor(() =>
      expect(screen.queryByTestId('event-graph-loading')).not.toBeInTheDocument()
    );

    expect(screen.getByRole('button', {name: 'All Envs'})).toBeInTheDocument();
    // Date selection is based on first seen unless selected by the user
    expect(
      screen.getByRole('button', {name: 'Since First Seen (19 days)'})
    ).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Filter events\u2026')).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Toggle graph series - Events'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Toggle graph series - Users'})
    ).toBeInTheDocument();
    expect(screen.getByRole('figure')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Close sidebar'})).toBeInTheDocument();
  });

  it('renders 90d instead of "Since First Seen" when the issue is older than 90d', async () => {
    const oldGroup = GroupFixture({
      firstSeen: new Date(Date.now() - 91 * 24 * 60 * 60 * 1000).toISOString(),
    });
    render(
      <GroupDataContextProvider group={oldGroup} project={oldGroup.project}>
        <EventDetailsHeader {...defaultProps} group={oldGroup} />
      </GroupDataContextProvider>,
      {organization}
    );
    expect(await screen.findByRole('button', {name: '90D'})).toBeInTheDocument();
  });

  it('resets pagination when searching while preserving the other filters', async () => {
    const [tagKey, tagValue] = ['user.email', 's@s.io'];
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/${tagKey}/values/`,
      body: [{key: tagKey, name: tagValue, value: tagValue}],
      method: 'GET',
    });

    const {router} = render(
      <GroupDataContextProvider group={group} project={group.project}>
        <EventDetailsHeader {...defaultProps} />
      </GroupDataContextProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/issues/${group.id}/events/`,
            query: {
              cursor: '2:0:0',
              environment: 'production',
              statsPeriod: '7d',
              sort: 'timestamp',
            },
          },
        },
      }
    );
    expect(router.location.query.cursor).toBe('2:0:0');

    // The search bar is a placeholder input until it is focused.
    await userEvent.click(await screen.findByPlaceholderText('Filter events\u2026'));
    await screen.findByTestId('search-query-builder');
    const search = screen.getByPlaceholderText('Filter events\u2026');
    await userEvent.type(search, `${tagKey}:`, {delay: null});
    await userEvent.click(await screen.findByRole('option', {name: tagValue}));
    await waitFor(() => {
      expect(router.location.query).toEqual({
        environment: 'production',
        statsPeriod: '7d',
        sort: 'timestamp',
        query: `${tagKey}:${tagValue}`,
      });
    });
    expect(router.historyAction).toBe('REPLACE');
  }, 20_000);

  it('keeps an empty query param when the search is cleared', async () => {
    const {router} = render(
      <GroupDataContextProvider group={group} project={group.project}>
        <EventDetailsHeader {...defaultProps} />
      </GroupDataContextProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/issues/${group.id}/events/`,
            query: {cursor: '2:0:0', query: 'release:1.0'},
          },
        },
      }
    );

    // The search bar is a placeholder input until it is hovered or focused.
    await userEvent.hover(await screen.findByDisplayValue('release:1.0'));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Clear search query'})
    );

    await waitFor(() => {
      expect(router.location.query).toEqual({query: ''});
    });
  });

  it('resets pagination when changing the time range while preserving the other filters', async () => {
    const {router} = render(
      <GroupDataContextProvider group={group} project={group.project}>
        <EventDetailsHeader {...defaultProps} />
      </GroupDataContextProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/issues/${group.id}/events/`,
            query: {
              cursor: '2:0:0',
              environment: 'production',
              statsPeriod: '7d',
              sort: 'timestamp',
              query: 'release:1.0',
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: '7D'}));
    expect(router.location.query.cursor).toBe('2:0:0');
    await userEvent.click(screen.getByRole('option', {name: 'Last 24 hours'}));

    await waitFor(() => {
      expect(router.location.query).toEqual({
        environment: 'production',
        statsPeriod: '24h',
        sort: 'timestamp',
        query: 'release:1.0',
      });
    });
    expect(router.historyAction).toBe('PUSH');
  });

  it('does not render timeline summary if disabled', async () => {
    render(
      <GroupDataContextProvider group={group} project={group.project}>
        <EventDetailsHeader {...defaultProps} />
      </GroupDataContextProvider>,
      {organization}
    );
    await waitFor(() =>
      expect(screen.queryByTestId('event-graph-loading')).not.toBeInTheDocument()
    );
    expect(screen.queryByText('Duration')).not.toBeInTheDocument();
  });

  it('renders occurrence summary if enabled', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/events/recommended/`,
      body: {data: event},
    });
    const uptimeGroup = GroupFixture({
      issueCategory: IssueCategory.UPTIME,
      issueType: IssueType.UPTIME_DOMAIN_FAILURE,
    });
    render(
      <GroupDataContextProvider group={uptimeGroup} project={uptimeGroup.project}>
        <EventDetailsHeader
          {...defaultProps}
          group={uptimeGroup}
          event={EventFixture({
            occurrence: {
              evidenceData: {},
              evidenceDisplay: [
                {name: 'Status Code', value: '500'},
                {name: 'Failure reason', value: 'bad things'},
              ],
            },
          })}
        />
      </GroupDataContextProvider>,
      {organization}
    );
    expect(await screen.findByText('Status Code')).toBeInTheDocument();
    expect(screen.getByText('500')).toBeInTheDocument();
    expect(screen.getByText('Reason')).toBeInTheDocument();
    expect(screen.getByText('bad things')).toBeInTheDocument();
  });
});
