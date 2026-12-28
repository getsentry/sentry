import {ActivityFeedFixture} from 'sentry-fixture/activityFeed';
import {AutofixSetupFixture} from 'sentry-fixture/autofixSetupFixture';
import {ConfigFixture} from 'sentry-fixture/config';
import {EnvironmentsFixture} from 'sentry-fixture/environments';
import {EventFixture} from 'sentry-fixture/event';
import {EventsStatsFixture} from 'sentry-fixture/events';
import {GroupFixture} from 'sentry-fixture/group';
import {LocationFixture} from 'sentry-fixture/locationFixture';
import {ProjectFixture} from 'sentry-fixture/project';
import {TagsFixture} from 'sentry-fixture/tags';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DocumentTitleManager} from 'sentry/components/sentryDocumentTitle/documentTitleManager';
import {translateSentryRoute} from 'sentry/router/translateSentryRoute';
import {ConfigStore} from 'sentry/stores/configStore';
import {GroupStore} from 'sentry/stores/groupStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {GroupSubstatus, IssueCategory} from 'sentry/types/group';

import GroupDetails from './groupDetails';
import * as GroupDetailsLayoutModule from './groupDetailsLayout';

const SAMPLE_EVENT_ALERT_TEXT =
  'You are viewing a sample error. Configure Sentry to start viewing real errors.';

describe('groupDetails', () => {
  const group = GroupFixture({issueCategory: IssueCategory.ERROR});
  const event = EventFixture();
  const project = ProjectFixture({teams: [TeamFixture()]});
  let hasSeenMock!: jest.Mock;

  const initialRouterConfig = {
    location: {pathname: `/organizations/org-slug/issues/${group.id}/`},
    route: '/organizations/:orgId/issues/:groupId/',
  };

  const defaultInit = initializeOrg<{groupId: string}>({});

  const recommendedUser = UserFixture({
    options: {...UserFixture().options, defaultIssueEvent: 'recommended'},
  });
  const latestUser = UserFixture({
    options: {...UserFixture().options, defaultIssueEvent: 'latest'},
  });
  const oldestUser = UserFixture({
    options: {...UserFixture().options, defaultIssueEvent: 'oldest'},
  });

  function MockComponent() {
    return <div>Group Details Mock</div>;
  }

  const createWrapper = (
    routerConfig = initialRouterConfig,
    organization = defaultInit.organization
  ) => {
    // Add project id to the url to skip over the _allp redirect
    setWindowLocation(`http://localhost/?project=${group.project.id}`);
    return render(<GroupDetails />, {organization, initialRouterConfig: routerConfig});
  };

  beforeEach(() => {
    PageFiltersStore.reset();
    MockApiClient.clearMockResponses();
    OrganizationStore.onUpdate(defaultInit.organization);
    act(() => ProjectsStore.loadInitialData(defaultInit.projects));

    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({url: '/assistant/', body: []});
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      body: {...group},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 200,
      body: {...event},
    });
    hasSeenMock = MockApiClient.addMockResponse({
      url: `/projects/org-slug/${project.slug}/issues/`,
      method: 'PUT',
      // The endpoint echoes the update. Responding with `hasSeen: false` flips the
      // group back to unseen, which re-triggers markEventSeen and re-renders the
      // whole page in a loop until the test ends.
      body: {hasSeen: true},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [project],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/first-last-release/`,
      method: 'GET',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/events/`,
      statusCode: 200,
      body: {data: [{'count()': 1}]},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/environments/`,
      body: EnvironmentsFixture(),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/tags/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/replay-count/',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${defaultInit.organization.slug}/${project.slug}/`,
      body: project,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/autofix/`,
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/seer/onboarding-check/`,
      body: {isSeerConfigured: false},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/autofix/setup/`,
      body: AutofixSetupFixture({}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/sentry-app-installations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/sentry-app-components/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/events-stats/`,
      body: {'count()': EventsStatsFixture(), 'count_unique(user)': EventsStatsFixture()},
      method: 'GET',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/attachments/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/flags/logs/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/users/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/releases/stats/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/integrations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/external-issues/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/integrations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/pull-requests/`,
      body: {pullRequests: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/repos/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/prompts-activity/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${defaultInit.organization.slug}/${project.slug}/events/${event.id}/owners/`,
      body: {owners: [], rules: []},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${defaultInit.organization.slug}/${project.slug}/events/${event.id}/actionable-items/`,
      body: {errors: []},
    });
  });

  afterEach(() => {
    GroupStore.reset();
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
    jest.restoreAllMocks();
  });

  it('renders the active Events tab from the matched route pattern', async () => {
    setWindowLocation(`http://localhost/?project=${group.project.id}`);
    render(<GroupDetails />, {
      organization: defaultInit.organization,
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {pathname: `${initialRouterConfig.location.pathname}events/`},
        children: [translateSentryRoute({path: 'events/', component: MockComponent})],
      },
    });

    expect(await screen.findByText('Group Details Mock')).toBeInTheDocument();
  });

  it.each(['button', 'Escape'])(
    'keeps the Seer drawer closed after closing with %s',
    async close => {
      // Keep the real page/drawer lifecycle without rendering unrelated issue content.
      jest
        .spyOn(GroupDetailsLayoutModule, 'GroupDetailsLayout')
        .mockImplementation(MockComponent);
      const organization = {...defaultInit.organization, hideAiFeatures: false};
      const query = {
        project: group.project.id,
        statsPeriod: '14d',
        seerDrawer: 'true',
        seerDrawerAction: 'retry_code_changes',
      };
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${group.id}/autofix/`,
        body: {autofix: null},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/seer/preferences/`,
        body: {code_mapping_repos: [], preference: null},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/onboarding-check/`,
        body: {isSeerConfigured: false},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/coding-agents/`,
        body: {integrations: []},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/seer/repos/`,
        body: [],
      });
      const {router} = createWrapper(
        {
          ...initialRouterConfig,
          location: LocationFixture({...initialRouterConfig.location, query}),
        },
        organization
      );

      const closeButton = await screen.findByRole('button', {name: 'Close Drawer'});
      if (close === 'button') {
        await userEvent.click(closeButton);
      } else {
        await userEvent.keyboard('{Escape}');
      }
      await waitFor(() => {
        expect(router.location.query).toEqual({
          project: group.project.id,
          statsPeriod: '14d',
        });
        expect(
          screen.queryByRole('complementary', {name: 'Seer drawer'})
        ).not.toBeInTheDocument();
      });
    }
  );

  it('opens the drawer named in the drawer query param and removes it on close', async () => {
    jest
      .spyOn(GroupDetailsLayoutModule, 'GroupDetailsLayout')
      .mockImplementation(MockComponent);
    const {router} = createWrapper({
      ...initialRouterConfig,
      location: LocationFixture({
        ...initialRouterConfig.location,
        query: {project: group.project.id, drawer: 'activity', filter: 'comments'},
      }),
    });

    expect(
      await screen.findByRole('complementary', {name: 'Issue Activity'})
    ).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', {name: 'Close Drawer'}));

    await waitFor(() => {
      expect(
        screen.queryByRole('complementary', {name: 'Issue Activity'})
      ).not.toBeInTheDocument();
    });
    expect(router.location.pathname).toBe(initialRouterConfig.location.pathname);
    expect(router.location.query).toEqual({project: group.project.id});
  });

  it('reopens the drawer for the new issue when moving to another issue', async () => {
    jest
      .spyOn(GroupDetailsLayoutModule, 'GroupDetailsLayout')
      .mockImplementation(MockComponent);
    const otherGroup = GroupFixture({
      id: '2',
      issueCategory: IssueCategory.ERROR,
      numComments: 3,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${otherGroup.id}/`,
      body: otherGroup,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${otherGroup.id}/events/recommended/`,
      body: event,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${otherGroup.id}/tags/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${otherGroup.id}/autofix/setup/`,
      body: AutofixSetupFixture({}),
    });
    const {router} = createWrapper({
      ...initialRouterConfig,
      location: LocationFixture({
        ...initialRouterConfig.location,
        query: {project: group.project.id, drawer: 'activity'},
      }),
    });

    expect(
      await screen.findByRole('complementary', {name: 'Issue Activity'})
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('3 comments')).not.toBeInTheDocument();

    act(() =>
      router.navigate(
        `/organizations/org-slug/issues/${otherGroup.id}/?project=${group.project.id}&drawer=activity`
      )
    );

    expect(await screen.findByLabelText('3 comments')).toBeInTheDocument();
  });

  it('redirects legacy seerDrawer links to the autofix tab', async () => {
    act(() => {
      ProjectsStore.loadInitialData([
        ProjectFixture({id: group.project.id, environments: ['qa', 'dev+test']}),
      ]);
    });
    jest
      .spyOn(GroupDetailsLayoutModule, 'GroupDetailsLayout')
      .mockImplementation(MockComponent);
    const organization = {
      ...defaultInit.organization,
      hideAiFeatures: false,
      features: [...defaultInit.organization.features, 'autofix-page'],
    };
    const {router} = createWrapper(
      {
        ...initialRouterConfig,
        location: {
          pathname:
            `${initialRouterConfig.location.pathname}?project=${group.project.id}` +
            '&environment=qa&environment=dev%2Btest&statsPeriod=7d' +
            '&extra=z&extra&extra=&extra=a+b&seerDrawer=true&seerDrawerAction=retry_code_changes',
        },
      },
      organization
    );

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/issues/${group.id}/autofix/`
      );
    });
    expect(router.location.query).toEqual({
      project: group.project.id,
      environment: ['qa', 'dev+test'],
      statsPeriod: '7d',
      extra: ['z', null, '', 'a b'],
      seerDrawerAction: 'retry_code_changes',
    });
    expect(router.historyAction).toBe('REPLACE');
  });

  it('renders', async () => {
    act(() => ProjectsStore.reset());
    createWrapper();

    expect(screen.queryByText(group.title)).not.toBeInTheDocument();

    act(() => ProjectsStore.loadInitialData(defaultInit.projects));

    expect(await screen.findByText(group.shortId)).toBeInTheDocument();

    // Sample event alert should not show up
    expect(screen.queryByText(SAMPLE_EVENT_ALERT_TEXT)).not.toBeInTheDocument();
    expect(hasSeenMock).toHaveBeenCalled();
  });

  it('replaces the history entry when redirecting from a short id', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.shortId}/`,
      body: {...group},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.shortId}/events/recommended/`,
      body: {...event},
    });

    const {router} = createWrapper({
      ...initialRouterConfig,
      location: {pathname: `/organizations/org-slug/issues/${group.shortId}/`},
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/org-slug/issues/${group.id}/`
      );
    });
    // Pushing would leave the short id URL in history, and going back to it
    // would redirect forward again, trapping the back button.
    expect(router.historyAction).toBe('REPLACE');
  });

  it('renders error when issue is not found', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      statusCode: 404,
    });
    MockApiClient.addMockResponse({
      url: `/organization/${defaultInit.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 404,
    });

    createWrapper();

    await waitFor(() =>
      expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument()
    );

    expect(
      await screen.findByText('The issue you were looking for was not found.')
    ).toBeInTheDocument();
  });

  it('retries the issue request after an initial load failure', async () => {
    const url = `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`;
    const failedRequest = MockApiClient.addMockResponse({url, statusCode: 500});
    setWindowLocation(`http://localhost/?project=${group.project.id}`);

    render(<GroupDetails />, {
      organization: defaultInit.organization,
      initialRouterConfig,
    });

    const retryButton = await screen.findByRole('button', {name: 'Retry'});
    expect(failedRequest).toHaveBeenCalledTimes(1);
    const retryRequest = MockApiClient.addMockResponse({url, body: group});
    await userEvent.click(retryButton);

    expect(await screen.findByText(group.shortId)).toBeInTheDocument();
    expect(retryRequest).toHaveBeenCalledTimes(1);
  });

  it('renders MissingProjectMembership when trying to access issue in project the user does not belong to', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      statusCode: 403,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 403,
    });

    createWrapper();
    expect(
      await screen.findByText(
        'No teams have access to this project yet. Ask an admin to add your team to this project.'
      )
    ).toBeInTheDocument();
  });

  it('fetches issue details for a given environment', async () => {
    const mock = MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      body: group,
    });

    const routerConfig = {
      ...initialRouterConfig,
      location: LocationFixture({
        ...initialRouterConfig.location,
        query: {environment: 'staging', project: group.project.id},
      }),
    };
    createWrapper(routerConfig);

    await waitFor(() =>
      expect(mock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: {
            collapse: ['release', 'tags', 'stats'],
            environment: ['staging'],
            expand: ['owners'],
          },
        })
      )
    );
  });

  it('shows Ongoing after posting a comment on a New issue', async () => {
    const url = `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`;
    const text = 'Investigating';
    const note = ActivityFeedFixture({data: {text}});
    MockApiClient.addMockResponse({url, body: {...group, substatus: GroupSubstatus.NEW}});
    MockApiClient.addMockResponse({
      url: `${url}comments/`,
      method: 'POST',
      match: [MockApiClient.matchData({text})],
      body: note,
    });

    setWindowLocation(`http://localhost/?project=${group.project.id}`);
    render(<GroupDetails />, {
      organization: defaultInit.organization,
      initialRouterConfig,
    });
    expect(await screen.findByText('New')).toBeInTheDocument();

    MockApiClient.addMockResponse({
      url,
      body: {
        ...group,
        substatus: GroupSubstatus.ONGOING,
        numComments: 1,
        activity: [note],
      },
    });
    const editor = screen.getByRole('combobox', {name: 'Add a comment'});
    // user-event does not yet recognize contenteditable="plaintext-only".
    editor.setAttribute('contenteditable', 'true');
    await userEvent.type(editor, text);
    await userEvent.click(screen.getByRole('button', {name: 'Submit comment'}));

    expect(await screen.findByText('Ongoing')).toBeInTheDocument();
  });

  it('renders alert for sample event', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/tags/`,
      body: [
        ...TagsFixture(),
        {key: 'sample_event', name: 'sample_event', topValues: []},
      ],
    });

    createWrapper();

    expect(await screen.findByText(SAMPLE_EVENT_ALERT_TEXT)).toBeInTheDocument();
  });

  it('renders error when project does not exist', async () => {
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/other-project-slug/issues/',
      method: 'PUT',
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      body: {...group, project: {slug: 'other-project-slug'}},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${defaultInit.organization.slug}/other-project-slug/`,
      body: {},
    });

    createWrapper();

    expect(
      await screen.findByText('The project other-project-slug does not exist')
    ).toBeInTheDocument();
  });

  it('uses /recommended endpoint when feature flag is on and no event is provided', async () => {
    const recommendedMock = MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 200,
      body: event,
    });

    createWrapper();

    await waitFor(() => expect(recommendedMock).toHaveBeenCalledTimes(1));
  });

  it('uses /latest endpoint when default is set to latest', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: latestUser}));
    const latestMock = MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/latest/`,
      statusCode: 200,
      body: event,
    });

    createWrapper();

    await waitFor(() => expect(latestMock).toHaveBeenCalledTimes(1));
  });

  it('uses /oldest endpoint when default is set to oldest', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: oldestUser}));
    const oldestMock = MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/oldest/`,
      statusCode: 200,
      body: event,
    });

    createWrapper();

    await waitFor(() => expect(oldestMock).toHaveBeenCalledTimes(1));
  });

  it('uses /recommended endpoint when default is set to recommended', async () => {
    ConfigStore.loadInitialData(ConfigFixture({user: recommendedUser}));
    const recommendedMock = MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 200,
      body: event,
    });

    createWrapper();

    await waitFor(() => expect(recommendedMock).toHaveBeenCalledTimes(1));
  });

  it('does not send hasSeen request when user is not a project member', async () => {
    const nonMemberProject = ProjectFixture({teams: [TeamFixture()], isMember: false});

    // Mock the group to belong to the non-member project
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      body: {...group, project: nonMemberProject, hasSeen: false},
    });

    act(() => ProjectsStore.loadInitialData([nonMemberProject]));

    createWrapper();

    // Wait for the component to render
    expect(await screen.findByText(group.shortId)).toBeInTheDocument();

    // Verify that the hasSeen request was NOT made
    expect(hasSeenMock).not.toHaveBeenCalled();
  });

  it('sets the document title without escape codes when given ANSI metadata', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${defaultInit.organization.slug}/issues/${group.id}/`,
      body: {
        ...group,
        metadata: {type: '\x1B[31mRequestError\x1B[0m', value: '\x1B[33mfailed\x1B[0m'},
      },
    });

    setWindowLocation(`http://localhost/?project=${group.project.id}`);
    render(
      <DocumentTitleManager>
        <GroupDetails />
      </DocumentTitleManager>,
      {organization: defaultInit.organization, initialRouterConfig}
    );

    await waitFor(() =>
      expect(document.title).toBe(
        `RequestError: failed — ${defaultInit.organization.slug} — ${group.project.slug}`
      )
    );
  });
});
