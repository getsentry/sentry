import type {ComponentProps} from 'react';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {Table} from '@sentry/scraps/table';

import {GuideStore} from 'sentry/stores/guideStore';
import {EventOrGroupType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {GroupStatus, IssueCategory, PriorityLevel} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import {IssueSelectionProvider} from 'sentry/views/issueList/issueSelectionContext';

import {StreamGroup} from './group';

jest.mock('sentry/utils/analytics');

function StreamGroupInTable(props: ComponentProps<typeof StreamGroup>) {
  return (
    <Table>
      <StreamGroup {...props} />
    </Table>
  );
}

describe('StreamGroup', () => {
  let group1!: Group;

  beforeEach(() => {
    group1 = GroupFixture({
      id: '1337',
      project: ProjectFixture({id: '13', slug: 'foo-project'}),
      type: EventOrGroupType.ERROR,
      lifetime: {
        firstSeen: '2017-10-10T02:41:20.000Z',
        lastSeen: '2017-10-16T02:41:20.000Z',
        count: '2',
        userCount: 1,
        stats: {},
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [ProjectFixture({slug: 'foo-project'})],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
  });

  afterEach(() => {
    jest.mocked(trackAnalytics).mockClear();
  });

  it('registers the issue stream guide anchor', async () => {
    render(<StreamGroupInTable group={group1} hasGuideAnchor />);

    expect(await screen.findByTestId('group')).toBeInTheDocument();
    expect(GuideStore.getState().anchors).toEqual(new Set(['issue_stream']));
  });

  it('can change priority', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      body: {data: {dismissed_ts: null}},
    });
    const mockModifyGroup = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      method: 'PUT',
      body: {priority: PriorityLevel.HIGH},
    });

    render(<StreamGroupInTable group={group1} query="is:unresolved" />);

    const priorityDropdown = screen.getByRole('button', {name: 'Modify issue priority'});
    expect(within(priorityDropdown).getByText('Med')).toBeInTheDocument();
    await userEvent.click(priorityDropdown);
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'High'}));
    expect(mockModifyGroup).toHaveBeenCalledWith(
      '/organizations/org-slug/issues/',
      expect.objectContaining({data: expect.objectContaining({priority: 'high'})})
    );
  });

  it('tracks clicks from issues stream', async () => {
    render(<StreamGroupInTable group={group1} query="is:unresolved" />);

    // skipHover - Prevent stacktrace preview from being rendered
    await userEvent.click(screen.getByText('RequestError'), {skipHover: true});
  });

  it('can select row', async () => {
    render(
      <IssueSelectionProvider visibleGroupIds={['1337']}>
        <StreamGroupInTable group={group1} query="is:unresolved" />
      </IssueSelectionProvider>
    );

    expect(await screen.findByTestId('group')).toBeInTheDocument();
    const checkbox = screen.getByRole('checkbox', {name: 'Select Issue'});
    expect(checkbox).not.toBeChecked();
    await userEvent.click(checkbox);
    expect(checkbox).toBeChecked();
    await userEvent.click(checkbox);
    expect(checkbox).not.toBeChecked();
  });

  it('shows first/last seen column', () => {
    render(
      <StreamGroupInTable
        group={group1}
        query="is:unresolved"
        withColumns={['firstSeen', 'lastSeen']}
      />
    );

    expect(screen.getByRole('time', {name: 'First Seen'})).toHaveTextContent('1w');
    expect(screen.getByRole('time', {name: 'Last Seen'})).toHaveTextContent('1d');
  });

  it('navigates to issue with correct params when clicked', async () => {
    const {router} = render(<StreamGroupInTable group={group1} query="is:unresolved" />);

    await userEvent.click(screen.getByTestId('group'));

    expect(router.location.pathname).toBe('/organizations/org-slug/issues/1337/');
    expect(router.location.query).toEqual({
      _allp: '1',
      project: '13',
      query: 'is:unresolved',
      referrer: 'issue-stream',
    });
  });

  describe('time range', () => {
    const organization = OrganizationFixture({
      features: ['issue-details-feed-time-range'],
    });

    it('carries a relative time range to an error issue', async () => {
      const {router} = render(
        <StreamGroupInTable group={group1} query="is:unresolved" />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/issues/',
              query: {statsPeriod: '7d', utc: 'true'},
            },
          },
        }
      );

      await userEvent.click(screen.getByTestId('group'));

      expect(router.location.query).toEqual(expect.objectContaining({statsPeriod: '7d'}));
    });

    it('carries an absolute time range to an error issue', async () => {
      const {router} = render(
        <StreamGroupInTable group={group1} query="is:unresolved" />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/issues/',
              query: {
                start: '2026-11-01T00:00:00',
                end: '2026-11-02T00:00:00',
                utc: 'true',
              },
            },
          },
        }
      );

      await userEvent.click(screen.getByTestId('group'));

      expect(router.location.query).toEqual(
        expect.objectContaining({
          start: '2026-11-01T00:00:00.000',
          end: '2026-11-02T00:00:00.000',
          utc: 'true',
        })
      );
      expect(router.location.query).not.toHaveProperty('statsPeriod');
    });

    it('does not carry the time range to other issue categories', async () => {
      const metricGroup = GroupFixture({
        id: '1337',
        project: ProjectFixture({id: '13', slug: 'foo-project'}),
        issueCategory: IssueCategory.METRIC,
      });
      const {router} = render(
        <StreamGroupInTable group={metricGroup} query="is:unresolved" />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/issues/',
              query: {statsPeriod: '7d'},
            },
          },
        }
      );

      await userEvent.click(screen.getByTestId('group'));

      expect(router.location.query).not.toHaveProperty('statsPeriod');
    });

    it('does not carry the time range without the flag', async () => {
      const {router} = render(
        <StreamGroupInTable group={group1} query="is:unresolved" />,
        {
          initialRouterConfig: {
            location: {
              pathname: '/organizations/org-slug/issues/',
              query: {statsPeriod: '7d'},
            },
          },
        }
      );

      await userEvent.click(screen.getByTestId('group'));

      expect(router.location.query).not.toHaveProperty('statsPeriod');
    });
  });

  it('displays unread indicator when issue is unread', async () => {
    const unreadGroup = GroupFixture({id: '1337', hasSeen: false});

    render(
      <IssueSelectionProvider visibleGroupIds={['1337']}>
        <StreamGroupInTable group={unreadGroup} query="is:unresolved" />
      </IssueSelectionProvider>
    );

    expect(await screen.findByTestId('unread-issue-indicator')).toBeInTheDocument();
  });

  it('displays resolved status', async () => {
    const resolvedGroup = GroupFixture({
      id: '1337',
      status: GroupStatus.RESOLVED,
      statusDetails: {},
    });

    render(<StreamGroupInTable group={resolvedGroup} query="is:unresolved" />);

    expect(await screen.findByTestId('resolved-issue')).toBeInTheDocument();
  });
});
