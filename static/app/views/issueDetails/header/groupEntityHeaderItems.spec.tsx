import {EventAttachmentFixture} from 'sentry-fixture/eventAttachment';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {EntityHeader} from '@sentry/scraps/entityHeader';

import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {GroupDataContextProvider} from 'sentry/views/issueDetails/groupDataContext';
import {RouteAnalyticsContext} from 'sentry/views/routeAnalyticsContextProvider';

import {
  getGroupMetadataItems,
  getGroupStatItems,
  getGroupTitleTags,
  useGroupMetadataItems,
} from './groupEntityHeaderItems';

describe('getGroupTitleTags', () => {
  it('returns no tags when neither applies', () => {
    expect(
      getGroupTitleTags({isAIDetectedIssue: false, hasErrorUpsampling: false})
    ).toEqual([null, null]);
  });

  it('returns the new badge for AI-detected issues', () => {
    const [newBadge, upsampled] = getGroupTitleTags({
      isAIDetectedIssue: true,
      hasErrorUpsampling: false,
    });
    expect(newBadge).not.toBeNull();
    expect(upsampled).toBeNull();
  });

  it('returns the upsampled tag when the project upsamples errors', () => {
    const [newBadge, upsampled] = getGroupTitleTags({
      isAIDetectedIssue: false,
      hasErrorUpsampling: true,
    });
    expect(newBadge).toBeNull();
    expect(upsampled).not.toBeNull();
  });
});

describe('getGroupStatItems', () => {
  const args = {
    baseUrl: '/organizations/org-slug/issues/1/',
    eventAndUserCountsEnabled: true,
    eventCount: '1234567',
    location: {
      pathname: '/organizations/org-slug/issues/1/',
      query: {project: '1'},
      search: '?project=1',
    },
    userCount: 4321,
    userCountEnabled: true,
    userCountPeriod: '(30d)',
  };

  it('returns no stats when the issue type hides counts', () => {
    expect(getGroupStatItems({...args, eventAndUserCountsEnabled: false})).toEqual([
      null,
      null,
    ]);
  });

  it('links events to the events tab with an abbreviated count', () => {
    const [events] = getGroupStatItems(args);
    expect(events).toEqual({
      label: {
        type: 'link',
        content: 'Events (total)',
        to: '/organizations/org-slug/issues/1/events/?project=1',
      },
      value: {
        type: 'text',
        content: formatAbbreviatedNumber(1234567),
        tooltip: (1234567).toLocaleString(),
      },
    });
  });

  it('links users to the user distribution with an abbreviated count', async () => {
    const {router} = render(
      <EntityHeader
        title={{type: 'text', label: 'Issue', value: 'Example issue'}}
        stats={{label: 'Issue stats', items: getGroupStatItems(args)}}
      />
    );

    const count = screen.getByText(formatAbbreviatedNumber(4321));
    expect(count).toBeVisible();
    await userEvent.hover(count);
    expect(await screen.findByText((4321).toLocaleString())).toBeVisible();
    await userEvent.unhover(count);
    await userEvent.click(screen.getByRole('link', {name: 'Users (30d)'}));

    expect(router.location.pathname).toBe('/organizations/org-slug/issues/1/');
    expect(router.location.query).toEqual({
      project: '1',
      drawer: 'distributions',
      tagKey: 'user',
    });
  });

  it('does not link users when there are none', () => {
    const [, users] = getGroupStatItems({...args, userCount: 0});
    expect(users).toEqual({
      label: 'Users (30d)',
      value: {type: 'text', content: '0', tooltip: '0'},
    });
  });
});

describe('getGroupMetadataItems', () => {
  const args = {
    attachments: {count: 0, hasMore: false},
    baseUrl: '/organizations/org-slug/issues/1/',
    culprit: undefined,
    isQuickFixable: false,
    isUnhandled: false,
    query: {project: '1'},
    replayCount: 0,
    replaysEnabled: true,
    status: undefined,
    userFeedbackEnabled: true,
    userReportCount: 0,
  };

  it('returns an empty slot for every item that does not apply', () => {
    expect(getGroupMetadataItems(args)).toEqual([
      null,
      null,
      null,
      null,
      null,
      null,
      null,
    ]);
  });

  it('marks unhandled issues as danger', () => {
    const [unhandled] = getGroupMetadataItems({...args, isUnhandled: true});
    expect(unhandled).toEqual({
      type: 'text',
      label: 'Handling',
      value: 'Unhandled',
      variant: 'danger',
    });
  });

  it('shows the status with a tooltip', () => {
    const [, status] = getGroupMetadataItems({
      ...args,
      status: {status: 'Ongoing', tooltip: 'This issue is no longer new.'},
    });
    expect(status).toMatchObject({type: 'text', label: 'Status', value: 'Ongoing'});
    expect(status).toHaveProperty('tooltip');
  });

  it('shows the culprit', () => {
    const [, , culprit] = getGroupMetadataItems({...args, culprit: 'app/foo.js'});
    expect(culprit).toEqual({type: 'text', label: 'Location', value: 'app/foo.js'});
  });

  it('links to attachments with their count', () => {
    const [, , , attachments] = getGroupMetadataItems({
      ...args,
      attachments: {count: 1, hasMore: false},
    });
    expect(attachments).toMatchObject({
      type: 'link',
      label: 'Attachments',
      value: '1',
      to: {
        pathname: '/organizations/org-slug/issues/1/attachments/',
        query: {project: '1'},
      },
    });
  });

  it('marks attachments with more pages with a plus', () => {
    const [, , , attachments] = getGroupMetadataItems({
      ...args,
      attachments: {count: 50, hasMore: true},
    });
    expect(attachments).toMatchObject({value: '50+'});
  });

  it('links to user reports when the page is enabled', () => {
    const items = getGroupMetadataItems({...args, userReportCount: 3});
    expect(items[4]).toMatchObject({
      type: 'link',
      label: 'User reports',
      value: '3',
      to: {pathname: '/organizations/org-slug/issues/1/feedback/'},
    });
    expect(
      getGroupMetadataItems({...args, userReportCount: 3, userFeedbackEnabled: false})[4]
    ).toBeNull();
  });

  it('links to replays, capped at 50+', () => {
    expect(getGroupMetadataItems({...args, replayCount: 7})[5]).toMatchObject({
      type: 'link',
      label: 'Replays',
      value: '7',
      to: {pathname: '/organizations/org-slug/issues/1/replays/'},
    });
    expect(getGroupMetadataItems({...args, replayCount: 50})[5]).toMatchObject({
      value: '50',
    });
    expect(getGroupMetadataItems({...args, replayCount: 51})[5]).toMatchObject({
      value: '50+',
    });
    expect(
      getGroupMetadataItems({...args, replayCount: 7, replaysEnabled: false})[5]
    ).toBeNull();
  });

  it('shows Seer quick fix', () => {
    const items = getGroupMetadataItems({...args, isQuickFixable: true});
    expect(items[6]).toMatchObject({
      type: 'text',
      label: 'Seer',
      value: 'Quick Fix',
      tooltip: 'Seer thinks this issue might be quick to fix',
    });
  });
});

describe('useGroupMetadataItems', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture();
  const group = GroupFixture({project});
  const attachmentsUrl = `/organizations/${organization.slug}/issues/${group.id}/attachments/`;

  function Providers({children}: {children?: React.ReactNode}) {
    return (
      <GroupDataContextProvider group={group} project={project}>
        {children}
      </GroupDataContextProvider>
    );
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/tags/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/replay-count/`,
      body: {},
    });
  });

  it('has no attachments item when there are no attachments', async () => {
    const attachments = MockApiClient.addMockResponse({url: attachmentsUrl, body: []});
    const {result} = renderHookWithProviders(
      () => useGroupMetadataItems({group, project}),
      {organization, additionalWrapper: Providers}
    );

    await waitFor(() => expect(attachments).toHaveBeenCalled());
    expect(result.current[3]).toBeNull();
  });

  it('counts a single attachment', async () => {
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture()],
    });
    const {result} = renderHookWithProviders(
      () => useGroupMetadataItems({group, project}),
      {organization, additionalWrapper: Providers}
    );

    await waitFor(() => expect(result.current[3]).toMatchObject({value: '1'}));
  });

  it('counts attachments across all pages', async () => {
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture()],
      headers: {'X-Hits': '100'},
    });
    const {result} = renderHookWithProviders(
      () => useGroupMetadataItems({group, project}),
      {organization, additionalWrapper: Providers}
    );

    await waitFor(() => expect(result.current[3]).toMatchObject({value: '100'}));
  });

  it('marks more than 100 attachments with a plus', async () => {
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture()],
      headers: {'X-Hits': '101'},
    });
    const {result} = renderHookWithProviders(
      () => useGroupMetadataItems({group, project}),
      {organization, additionalWrapper: Providers}
    );

    await waitFor(() => expect(result.current[3]).toMatchObject({value: '100+'}));
    expect(result.current[3]).toMatchObject({
      to: {pathname: expect.stringContaining('/attachments/')},
    });
  });

  it('shows Seer quick fix only when AI features are allowed', async () => {
    const fixableGroup = GroupFixture({project, seerFixabilityScore: 0.9});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${fixableGroup.id}/attachments/`,
      body: [],
    });

    const {result: allowed} = renderHookWithProviders(
      () => useGroupMetadataItems({group: fixableGroup, project}),
      {organization, additionalWrapper: Providers}
    );
    await waitFor(() => expect(allowed.current[6]).toMatchObject({value: 'Quick Fix'}));

    const {result: hidden} = renderHookWithProviders(
      () => useGroupMetadataItems({group: fixableGroup, project}),
      {
        organization: OrganizationFixture({hideAiFeatures: true}),
        additionalWrapper: Providers,
      }
    );
    expect(hidden.current[6]).toBeNull();
  });

  it('links to replays and reports them to route analytics', async () => {
    MockApiClient.addMockResponse({url: attachmentsUrl, body: []});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/replay-count/`,
      body: {[group.id]: 3},
    });
    const setRouteAnalyticsParams = jest.fn();
    const {result} = renderHookWithProviders(
      () => useGroupMetadataItems({group, project}),
      {
        organization,
        additionalWrapper: ({children}) => (
          <RouteAnalyticsContext
            value={{
              previousUrl: '',
              setDisableRouteAnalytics: jest.fn(),
              setEventNames: jest.fn(),
              setOrganization: jest.fn(),
              setRouteAnalyticsParams,
            }}
          >
            <Providers>{children}</Providers>
          </RouteAnalyticsContext>
        ),
      }
    );

    expect(setRouteAnalyticsParams).toHaveBeenCalledWith({group_has_replay: false});
    await waitFor(() =>
      expect(result.current[5]).toMatchObject({type: 'link', value: '3'})
    );
    expect(setRouteAnalyticsParams).toHaveBeenLastCalledWith({group_has_replay: true});
  });
});
