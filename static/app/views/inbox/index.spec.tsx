import {matchRoutes} from 'react-router';
import {ActivityFeedFixture} from 'sentry-fixture/activityFeed';
import {EventFixture} from 'sentry-fixture/event';
import {GroupFixture} from 'sentry-fixture/group';
import {InboxItemFixture} from 'sentry-fixture/inboxItem';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Container} from '@sentry/scraps/layout';

import {PRELOAD_HANDLE} from 'sentry/router/preload';
import {buildRoutes} from 'sentry/router/routes';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {GroupActivityType, type GroupActivity} from 'sentry/types/group';
import Inbox from 'sentry/views/inbox';
import {InvestigationDetailFixture} from 'sentry/views/investigations/fixtures';

import type {InboxItem, InboxSubjectRef} from './types';

const inboxPath = '/organizations/org-slug/inbox/';
const inboxRoute = matchRoutes(buildRoutes(), inboxPath)?.at(-2)?.route;
if (!inboxRoute?.path || !inboxRoute.children) {
  throw new Error('The Inbox layout route must have preview children.');
}

const INBOX_ROUTER_CONFIG = {
  route: inboxRoute.path,
  children: inboxRoute.children,
  location: {pathname: inboxPath},
};

const NEXT_CURSOR = '2020-01-01T00:00:00+00:00|3:0:0';

function mockIssuePreviewRequests(groupId: string, activity: GroupActivity[] = []) {
  MockApiClient.addMockResponse({url: '/organizations/org-slug/replay-count/', body: {}});
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/`,
    body: GroupFixture({id: groupId, metadata: {type: 'TypeError'}, activity}),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/events/recommended/`,
    body: EventFixture({id: 'event-id'}),
  });
  MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
  MockApiClient.addMockResponse({
    url: '/projects/org-slug/project-slug/events/event-id/owners/',
    body: {owners: [], rules: []},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/attachments/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/first-last-release/`,
    body: {firstRelease: null, lastRelease: null},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/integrations/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/external-issues/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/sentry-app-components/',
    body: [],
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/sentry-app-installations/',
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/pull-requests/`,
    body: {pullRequests: []},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/issues/${groupId}/related/`,
    body: {data: [], investigations: [], meta: {types: []}},
  });
}

describe('Inbox', () => {
  const organization = OrganizationFixture({features: ['universal-inbox']});

  const issueItem = InboxItemFixture({
    id: '1',
    subject: {
      type: 'issue',
      id: '7656018581',
      title: "TypeError: Cannot read properties of undefined (reading 'id')",
      metadata: {shortId: 'PROJECT-42', project: {id: '1', slug: 'project'}},
    },
  });
  const notebookItem = InboxItemFixture({
    id: '2',
    subject: {
      type: 'notebook',
      id: '1000210',
      title: 'OperationalError: could not connect to server',
      metadata: {},
    },
    eventTypes: ['notebook.user_mentioned'],
    latestEvent: {
      id: '2',
      type: 'notebook.user_mentioned',
      actor: {type: 'user', id: '2', name: 'Jane Doe', avatar: null},
      data: {blockId: null, commentId: '1'},
      summary: 'Mentioned you in a comment',
      isUnread: true,
      dateAdded: '2020-01-01T00:00:00.000Z',
    },
    subtitle: 'Mentioned you in a comment',
  });
  const readNotebookItem = InboxItemFixture({
    id: '3',
    subject: {
      type: 'notebook',
      id: '1000209',
      title: 'Checkout latency regression',
      metadata: {},
    },
    eventTypes: ['notebook.completed'],
    latestEvent: {
      id: '3',
      type: 'notebook.completed',
      actor: {type: 'system', id: null, name: 'Sentry', avatar: null},
      data: {seerRunId: '1'},
      summary: 'Investigation completed',
      isUnread: false,
      dateAdded: '2020-01-01T00:00:00.000Z',
    },
    subtitle: 'Investigation completed',
    isUnread: false,
    unreadEventCount: 0,
  });

  function asRead(item: InboxItem): InboxItem {
    return {
      ...item,
      isUnread: false,
      unreadEventCount: 0,
      latestEvent: {...item.latestEvent, isUnread: false},
    };
  }

  let updateRequest: jest.Mock;

  async function expectMarkedRead(subject: InboxSubjectRef) {
    await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(1));
    expect(updateRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/inbox/',
      expect.objectContaining({
        method: 'PUT',
        query: {subject_type: [subject.type], subject_id: subject.id},
        data: {isRead: true},
      })
    );
  }

  beforeAll(async () => {
    await Promise.all(
      INBOX_ROUTER_CONFIG.children.map(({handle}) => {
        const preloadHandle = handle as {[PRELOAD_HANDLE]: () => Promise<unknown>};
        return preloadHandle[PRELOAD_HANDLE]();
      })
    );
  });

  beforeEach(() => {
    localStorage.clear();
    jest.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1024);
    ProjectsStore.reset();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      body: [issueItem, notebookItem, readNotebookItem],
    });
    updateRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      method: 'PUT',
      body: {updatedCount: 1},
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('shows subject titles and event summaries with short IDs and project icons for issues', async () => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    expect(
      await screen.findByRole('link', {name: issueItem.subject.title})
    ).toHaveAttribute('href', '/organizations/org-slug/inbox/issue/7656018581/');
    expect(screen.getByText('PROJECT-42')).toBeInTheDocument();
    expect(screen.getByTestId('platform-icon-default')).toBeInTheDocument();
    act(() => {
      ProjectsStore.loadInitialData([ProjectFixture({id: '1', platform: 'python'})]);
    });
    expect(screen.getByTestId('platform-icon-python')).toBeInTheDocument();
    expect(screen.getByText('Assigned to you')).toBeInTheDocument();
    expect(
      screen.getByRole('link', {name: notebookItem.subject.title})
    ).toBeInTheDocument();
    expect(screen.getByText('Mentioned you in a comment')).toBeInTheDocument();
  });

  it('shows an empty state when there are no items', async () => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/inbox/', body: []});

    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    expect(await screen.findByText('Your inbox is empty')).toBeInTheDocument();
  });

  it('links to the Inbox notification settings', async () => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    await userEvent.click(screen.getByRole('button', {name: 'Inbox actions'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Notification settings'})
    ).toHaveAttribute('href', '/settings/account/notifications/inbox/');
  });

  it.each(['Mark all as read', 'Archive all read'])('can cancel %s', async action => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Inbox actions'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: action}));
    await userEvent.click(await screen.findByRole('button', {name: 'Cancel'}));

    expect(updateRequest).not.toHaveBeenCalled();
    expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(2);
    expect(
      screen.getByRole('link', {name: readNotebookItem.subject.title})
    ).toBeInTheDocument();
  });

  it('marks the entire inbox as read after confirmation', async () => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Inbox actions'}));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Mark all as read'})
    );
    expect(updateRequest).not.toHaveBeenCalled();
    MockApiClient.addMockResponse({
      url: inboxPath,
      body: [asRead(issueItem), asRead(notebookItem), readNotebookItem],
    });
    await userEvent.click(await screen.findByRole('button', {name: 'Mark all as read'}));

    expect(updateRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/inbox/',
      expect.objectContaining({method: 'PUT', query: {}, data: {isRead: true}})
    );
    expect(screen.queryByTestId('unread-inbox-item-indicator')).not.toBeInTheDocument();
  });

  it('archives only read items across the inbox after confirmation', async () => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});
    renderGlobalModal();

    await screen.findByRole('link', {name: readNotebookItem.subject.title});
    await userEvent.click(screen.getByRole('button', {name: 'Inbox actions'}));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Archive all read'})
    );
    expect(updateRequest).not.toHaveBeenCalled();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      body: [issueItem, notebookItem],
    });
    await userEvent.click(await screen.findByRole('button', {name: 'Archive all read'}));

    expect(updateRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/inbox/',
      expect.objectContaining({
        method: 'PUT',
        data: {isArchived: true},
        query: {is_read: 'true'},
      })
    );
    expect(
      screen.queryByRole('link', {name: readNotebookItem.subject.title})
    ).not.toBeInTheDocument();
    expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(2);
  });

  it('shows an error state when items fail to load', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      statusCode: 500,
      body: {detail: 'Internal Error'},
    });

    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    expect(
      await screen.findByText('There was an error loading data.')
    ).toBeInTheDocument();
  });

  describe('infinite scrolling', () => {
    const OriginalIntersectionObserver = window.IntersectionObserver;
    let setFooterInView: (isIntersecting: boolean) => void;
    const nextPage = {
      url: inboxPath,
      match: [MockApiClient.matchQuery({cursor: NEXT_CURSOR})],
    };

    beforeEach(() => {
      let footerInView = false;
      window.IntersectionObserver = class extends OriginalIntersectionObserver {
        constructor(private callback: IntersectionObserverCallback) {
          super(callback);
        }

        override observe(target: Element) {
          setFooterInView = isIntersecting => {
            footerInView = isIntersecting;
            this.callback([{target, isIntersecting} as IntersectionObserverEntry], this);
          };
          setFooterInView(footerInView);
        }
      };
      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [issueItem],
        headers: {
          Link: `<http://localhost/?cursor=${encodeURIComponent(NEXT_CURSOR)}>; rel="next"; results="true"; cursor="${NEXT_CURSOR}"`,
        },
      });
    });

    afterEach(() => {
      window.IntersectionObserver = OriginalIntersectionObserver;
    });

    it('appends pages while the footer is in view', async () => {
      const nextPageRequest = MockApiClient.addMockResponse({
        ...nextPage,
        body: [notebookItem],
        headers: {
          Link: '<http://localhost/?cursor=last>; rel="next"; results="true"; cursor="last"',
        },
      });
      const lastPageRequest = MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({cursor: 'last'})],
        body: [readNotebookItem],
      });
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      await screen.findByRole('button', {name: 'Show more'});
      act(() => setFooterInView(false));
      expect(nextPageRequest).not.toHaveBeenCalled();
      act(() => {
        setFooterInView(true);
        setFooterInView(true);
      });

      expect(
        await screen.findByRole('link', {name: readNotebookItem.subject.title})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();
      expect(nextPageRequest).toHaveBeenCalledTimes(1);
      expect(lastPageRequest).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('button', {name: 'Show more'})).not.toBeInTheDocument();
    });

    it('keeps loaded items visible and retries a failed page on request', async () => {
      const failedPageRequest = MockApiClient.addMockResponse({
        ...nextPage,
        statusCode: 500,
        body: {detail: 'Internal Error'},
      });
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      await screen.findByRole('button', {name: 'Show more'});
      act(() => setFooterInView(true));
      expect(
        await screen.findByText('Unable to load more inbox items.')
      ).toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();
      expect(failedPageRequest).toHaveBeenCalledTimes(1);

      MockApiClient.addMockResponse({...nextPage, body: [readNotebookItem]});
      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
      expect(
        await screen.findByRole('link', {name: readNotebookItem.subject.title})
      ).toBeInTheDocument();
    });
  });

  it('selects an item from the list', async () => {
    const {router} = render(<Inbox />, {
      organization,
      initialRouterConfig: INBOX_ROUTER_CONFIG,
    });

    const item = await screen.findByRole('link', {
      name: /OperationalError: could not connect to server/,
    });
    expect(item).not.toHaveAttribute('aria-current');

    await userEvent.click(item);

    expect(router.location.pathname).toBe(
      '/organizations/org-slug/inbox/notebook/1000210/'
    );
    expect(item).toHaveAttribute('aria-current', 'true');
    await expectMarkedRead(notebookItem.subject);
  });

  it('opens the notebook preview and returns to the index', async () => {
    const detailUrl = '/organizations/org-slug/notebooks/1000210/';
    MockApiClient.addMockResponse({
      url: detailUrl,
      body: InvestigationDetailFixture({
        id: '1000210',
        title: 'OperationalError: could not connect to server',
      }),
    });
    MockApiClient.addMockResponse({url: `${detailUrl}comments/`, body: []});
    MockApiClient.addMockResponse({url: `${detailUrl}comment-counts/`, body: {}});
    MockApiClient.addMockResponse({
      url: `${detailUrl}presence/`,
      method: 'PUT',
      body: {viewers: [], total: 0, heartbeatIntervalMs: 5000},
    });

    const {router} = render(<Inbox />, {
      organization: OrganizationFixture({
        features: ['universal-inbox', 'investigations'],
        openMembership: true,
      }),
      initialRouterConfig: INBOX_ROUTER_CONFIG,
    });

    expect(screen.getByText('No item selected')).toBeInTheDocument();

    const issueCheckbox = {name: `Select ${issueItem.subject.title}`};
    await userEvent.click(await screen.findByRole('checkbox', issueCheckbox));
    await userEvent.click(
      screen.getByRole('link', {name: /OperationalError: could not connect to server/})
    );

    expect(
      await screen.findByRole('heading', {
        level: 2,
        name: 'Investigation, OperationalError: could not connect to server',
      })
    ).toBeInTheDocument();
    expect(screen.getByRole('checkbox', issueCheckbox)).toBeChecked();

    router.navigate(-1);

    expect(screen.getByText('No item selected')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', issueCheckbox)).toBeChecked();
  });

  it('does not carry query params between items', async () => {
    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {
          pathname: '/organizations/org-slug/inbox/',
          query: {project: '1', environment: 'production'},
        },
      },
    });

    expect(
      await screen.findByRole('link', {
        name: /OperationalError: could not connect to server/,
      })
    ).toHaveAttribute('href', '/organizations/org-slug/inbox/notebook/1000210/');
  });

  it('selects and marks read only the issue when a notebook has the same subject ID', async () => {
    mockIssuePreviewRequests('7656018581');
    const notebook = {
      ...notebookItem,
      subject: {...notebookItem.subject, id: issueItem.subject.id},
      url: `https://sentry.example.com/organizations/org-slug/inbox/notebook/${issueItem.subject.id}/`,
    };
    MockApiClient.addMockResponse({
      url: inboxPath,
      body: jest
        .fn()
        .mockReturnValueOnce([notebook, issueItem])
        .mockReturnValue([notebook, asRead(issueItem)]),
    });

    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {pathname: '/organizations/org-slug/inbox/issue/7656018581/'},
      },
    });

    expect(
      await screen.findByRole('heading', {name: 'Issue, TypeError'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', {name: /TypeError: Cannot read properties/})
    ).toHaveAttribute('aria-current', 'true');
    expect(
      screen.getByRole('link', {name: notebookItem.subject.title})
    ).not.toHaveAttribute('aria-current');
    await expectMarkedRead(issueItem.subject);
    expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(1);
  });

  it('previews the issue in the url when it is not in the loaded items', async () => {
    mockIssuePreviewRequests('9999');

    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {pathname: '/organizations/org-slug/inbox/issue/9999/'},
      },
    });

    expect(
      await screen.findByRole('heading', {name: 'Issue, TypeError'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', {name: /TypeError: Cannot read properties/})
    ).not.toHaveAttribute('aria-current');
    await expectMarkedRead({type: 'issue', id: '9999'});
  });

  it('highlights and scrolls to the activity selected by the URL fragment', async () => {
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    mockIssuePreviewRequests(issueItem.subject.id, [
      ActivityFeedFixture({id: '123', data: {text: 'First comment'}}),
      ActivityFeedFixture({id: '456', data: {text: 'Second comment'}}),
    ]);
    const issuePath = `/organizations/${organization.slug}/inbox/issue/${issueItem.subject.id}`;
    const currentActivity = '[aria-current="location"]';
    const {router} = render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {pathname: `${issuePath}#activity=456`},
      },
    });

    const secondComment = await screen.findByText('Second comment');
    const highlightedRow = secondComment.closest(currentActivity);
    expect(highlightedRow).toBeInTheDocument();
    await waitFor(() => expect(scrollIntoView.mock.contexts).toContain(highlightedRow));

    router.navigate(`${issuePath}#activity-123`);

    await waitFor(() => {
      const firstRow = screen.getByText('First comment').closest(currentActivity);
      expect(firstRow).toBeInTheDocument();
      expect(scrollIntoView.mock.contexts).toContain(firstRow);
    });
    expect(
      screen.queryByText('Second comment')?.closest(currentActivity)
    ).not.toBeInTheDocument();

    router.navigate(`${issuePath}#activity-missing`);

    await waitFor(() =>
      expect(
        screen.queryByText('First comment')?.closest(currentActivity)
      ).not.toBeInTheDocument()
    );
  });

  it('reopens the issue drawer for the next previewed issue', async () => {
    const otherIssueId = '7656018582';
    const nextPath = `/organizations/org-slug/inbox/issue/${otherIssueId}/`;
    mockIssuePreviewRequests(issueItem.subject.id, [
      ActivityFeedFixture({id: '123', data: {text: 'First issue comment'}}),
    ]);
    mockIssuePreviewRequests(otherIssueId, [
      ActivityFeedFixture({id: '456', data: {text: 'Next issue comment'}}),
    ]);
    const {router} = render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {
          pathname: `/organizations/org-slug/inbox/issue/${issueItem.subject.id}/`,
          query: {subjectType: 'issue', drawer: 'activity'},
        },
      },
    });

    const drawer = await screen.findByRole('complementary', {name: 'Issue Activity'});
    expect(await within(drawer).findByText('First issue comment')).toBeInTheDocument();

    act(() => router.navigate(`${nextPath}?subjectType=issue&drawer=activity`));

    // The first issue's drawer closes, and one opens for the next issue.
    await waitFor(() => {
      const nextDrawer = screen.getByRole('complementary', {name: 'Issue Activity'});
      expect(within(nextDrawer).getByText('Next issue comment')).toBeInTheDocument();
    });
    expect(screen.queryByText('First issue comment')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
    await waitFor(() => expect(router.location.query).toEqual({subjectType: 'issue'}));
    expect(router.location.pathname).toBe(nextPath);
  });

  it('reveals the linked activity inside a collapsed status rollup', async () => {
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    mockIssuePreviewRequests(issueItem.subject.id, [
      {
        id: '4',
        type: GroupActivityType.SET_REGRESSION,
        dateCreated: '2026-07-20T12:00:00Z',
        data: {},
      },
      {
        id: '3',
        type: GroupActivityType.SET_RESOLVED,
        dateCreated: '2026-07-20T11:00:00Z',
        data: {},
      },
      {
        id: '2',
        type: GroupActivityType.SET_REGRESSION,
        dateCreated: '2026-07-20T10:00:00Z',
        data: {},
      },
      {
        id: '1',
        type: GroupActivityType.SET_RESOLVED,
        dateCreated: '2026-07-20T09:00:00Z',
        data: {},
      },
    ]);

    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {
          pathname: `/organizations/${organization.slug}/inbox/issue/${issueItem.subject.id}#activity-1`,
        },
      },
    });

    expect(await screen.findByRole('button', {name: 'Hide 2 events'})).toBeVisible();
    const [latestResolution, olderResolution] = screen.getAllByText('Resolved');
    const highlightedRow = olderResolution!.closest('[aria-current="location"]');
    expect(highlightedRow).toBeInTheDocument();
    expect(latestResolution!.closest('[aria-current="location"]')).toBeNull();
    await waitFor(() => expect(scrollIntoView.mock.contexts).toContain(highlightedRow));
  });

  it('marks an item outside the loaded page and filters as read', async () => {
    mockIssuePreviewRequests(issueItem.subject.id);
    const listRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      body: [notebookItem],
      headers: {
        Link: `<http://localhost/?cursor=${encodeURIComponent(NEXT_CURSOR)}>; rel="next"; results="true"; cursor="${NEXT_CURSOR}"`,
      },
    });
    const nextPageRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      match: [MockApiClient.matchQuery({cursor: NEXT_CURSOR})],
      body: [issueItem],
    });

    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {
          pathname: `/organizations/org-slug/inbox/issue/${issueItem.subject.id}/`,
          query: {subjectType: 'notebook'},
        },
      },
    });

    expect(
      await screen.findByRole('heading', {name: 'Issue, TypeError'})
    ).toBeInTheDocument();
    await expectMarkedRead(issueItem.subject);
    await waitFor(() => expect(listRequest).toHaveBeenCalledTimes(2));
    expect(nextPageRequest).not.toHaveBeenCalled();
    expect(screen.getByRole('button', {name: 'Show more'})).toBeInTheDocument();
    expect(
      screen.queryByRole('link', {name: /TypeError: Cannot read properties/})
    ).not.toBeInTheDocument();
  });

  it('does not mark an item that is already read', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/notebooks/1000209/',
      body: InvestigationDetailFixture({id: '1000209'}),
    });

    render(<Inbox />, {
      organization,
      initialRouterConfig: {
        ...INBOX_ROUTER_CONFIG,
        location: {pathname: '/organizations/org-slug/inbox/notebook/1000209/'},
      },
    });

    expect(
      await screen.findByRole('link', {name: /Checkout latency regression/})
    ).toHaveAttribute('aria-current', 'true');
    expect(updateRequest).not.toHaveBeenCalled();
  });

  it('does not mark items as read without viewing them', async () => {
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    expect(await screen.findByText('No item selected')).toBeInTheDocument();
    expect(updateRequest).not.toHaveBeenCalled();
  });

  it('selects items with checkboxes without opening them', async () => {
    const {router} = render(<Inbox />, {
      organization,
      initialRouterConfig: INBOX_ROUTER_CONFIG,
    });

    const checkbox = await screen.findByRole('checkbox', {
      name: 'Select OperationalError: could not connect to server',
    });
    expect(checkbox).not.toBeChecked();

    await userEvent.click(checkbox);

    expect(checkbox).toBeChecked();
    expect(
      screen.getByRole('checkbox', {name: 'Select Checkout latency regression'})
    ).not.toBeChecked();
    expect(router.location.pathname).toBe('/organizations/org-slug/inbox/');

    await userEvent.click(checkbox);

    expect(checkbox).not.toBeChecked();
  });

  it('selects and clears a checkbox range with Shift-click', async () => {
    const user = userEvent.setup();
    render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

    const firstCheckbox = await screen.findByRole('checkbox', {
      name: `Select ${issueItem.subject.title}`,
    });
    const middleCheckbox = screen.getByRole('checkbox', {
      name: `Select ${notebookItem.subject.title}`,
    });
    const lastCheckbox = screen.getByRole('checkbox', {
      name: `Select ${readNotebookItem.subject.title}`,
    });

    await user.click(firstCheckbox);
    await user.keyboard('{Shift>}');
    await user.click(lastCheckbox);
    expect(middleCheckbox).toBeChecked();
    expect(lastCheckbox).toBeChecked();

    await user.click(middleCheckbox);
    await user.keyboard('{/Shift}');

    expect(firstCheckbox).toBeChecked();
    expect(middleCheckbox).not.toBeChecked();
    expect(lastCheckbox).not.toBeChecked();
  });

  describe('individual actions', () => {
    function mockInboxWithNotebookMarkedUnread(issue = issueItem) {
      return MockApiClient.addMockResponse({
        url: inboxPath,
        body: [
          issue,
          notebookItem,
          {
            ...readNotebookItem,
            isUnread: true,
            lastReadAt: null,
            unreadEventCount: readNotebookItem.eventCount,
            latestEvent: {...readNotebookItem.latestEvent, isUnread: true},
          },
        ],
      });
    }

    it('marks only that item as read without opening it', async () => {
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      const selectedCheckbox = await screen.findByRole('checkbox', {
        name: `Select ${notebookItem.subject.title}`,
      });
      await userEvent.click(selectedCheckbox);
      const actions = screen.getByRole('button', {
        name: `Actions for ${issueItem.subject.title}`,
      });
      await userEvent.hover(actions);
      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [asRead(issueItem), notebookItem, readNotebookItem],
      });
      await userEvent.click(actions);
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Mark as read'})
      );

      await waitFor(() =>
        expect(updateRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/inbox/',
          expect.objectContaining({
            method: 'PUT',
            query: {id: [issueItem.id]},
            data: {isRead: true},
          })
        )
      );
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(1);
      expect(selectedCheckbox).toBeChecked();
      expect(router.location.pathname).toBe('/organizations/org-slug/inbox/');

      await userEvent.click(actions);
      expect(
        await screen.findByRole('menuitemradio', {name: 'Mark as unread'})
      ).toBeInTheDocument();
    });

    it('marks only that item as unread without opening it', async () => {
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      const selectedCheckbox = await screen.findByRole('checkbox', {
        name: `Select ${notebookItem.subject.title}`,
      });
      await userEvent.click(selectedCheckbox);
      const actions = screen.getByRole('button', {
        name: `Actions for ${readNotebookItem.subject.title}`,
      });
      await userEvent.hover(actions);
      await userEvent.click(actions);
      const refetch = mockInboxWithNotebookMarkedUnread();
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Mark as unread'})
      );

      await waitFor(() => expect(refetch).toHaveBeenCalled());
      expect(updateRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/inbox/',
        expect.objectContaining({
          method: 'PUT',
          query: {id: [readNotebookItem.id]},
          data: {isRead: false},
        })
      );
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(3);
      expect(selectedCheckbox).toBeChecked();
      expect(router.location.pathname).toBe('/organizations/org-slug/inbox/');

      await userEvent.click(actions);
      expect(
        await screen.findByRole('menuitemradio', {name: 'Mark as read'})
      ).toBeInTheDocument();
    });

    it('keeps the open item unread when explicitly marked unread', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/notebooks/1000209/',
        body: InvestigationDetailFixture({id: '1000209'}),
      });
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {pathname: '/organizations/org-slug/inbox/notebook/1000209/'},
        },
      });

      await userEvent.click(
        await screen.findByRole('button', {
          name: `Actions for ${readNotebookItem.subject.title}`,
        })
      );
      mockInboxWithNotebookMarkedUnread();
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Mark as unread'})
      );

      await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(1));
      expect(updateRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/inbox/',
        expect.objectContaining({query: {id: ['3']}, data: {isRead: false}})
      );
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(3);
      expect(router.location.pathname).toBe(
        '/organizations/org-slug/inbox/notebook/1000209/'
      );
    });

    it('waits for auto-mark-read before sending an explicit mark-unread update', async () => {
      mockIssuePreviewRequests(issueItem.subject.id);
      const readResponse = Promise.withResolvers<void>();
      const autoReadRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        method: 'PUT',
        match: [MockApiClient.matchData({isRead: true})],
        body: {updatedCount: 1},
        asyncDelay: readResponse.promise,
      });
      render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {
            pathname: `/organizations/org-slug/inbox/issue/${issueItem.subject.id}/`,
          },
        },
      });

      await waitFor(() => expect(autoReadRequest).toHaveBeenCalledTimes(1));
      const actions = screen.getByRole('button', {
        name: `Actions for ${issueItem.subject.title}`,
      });
      await userEvent.click(actions);
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Mark as unread'})
      );

      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(2);
      expect(updateRequest).not.toHaveBeenCalled();

      await act(() => {
        readResponse.resolve();
        return readResponse.promise;
      });

      await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(1));
      expect(updateRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/inbox/',
        expect.objectContaining({query: {id: [issueItem.id]}, data: {isRead: false}})
      );
      await waitFor(() => expect(actions).toBeEnabled());
      await userEvent.click(actions);
      expect(
        await screen.findByRole('menuitemradio', {name: 'Mark as read'})
      ).toBeInTheDocument();
    });

    it('marks an explicitly unread item read when reopened after viewing another item', async () => {
      mockIssuePreviewRequests(issueItem.subject.id);
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/notebooks/1000209/',
        body: InvestigationDetailFixture({id: '1000209'}),
      });
      render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {pathname: '/organizations/org-slug/inbox/notebook/1000209/'},
        },
      });

      await userEvent.click(
        await screen.findByRole('button', {
          name: `Actions for ${readNotebookItem.subject.title}`,
        })
      );
      mockInboxWithNotebookMarkedUnread();
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Mark as unread'})
      );
      await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(1));
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(3);

      mockInboxWithNotebookMarkedUnread(asRead(issueItem));
      await userEvent.click(screen.getByRole('link', {name: issueItem.subject.title}));
      await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(2));
      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [asRead(issueItem), notebookItem, readNotebookItem],
      });
      await userEvent.click(
        screen.getByRole('link', {name: readNotebookItem.subject.title})
      );

      await waitFor(() => expect(updateRequest).toHaveBeenCalledTimes(3));
      expect(updateRequest).toHaveBeenLastCalledWith(
        '/organizations/org-slug/inbox/',
        expect.objectContaining({
          query: {subject_type: ['notebook'], subject_id: readNotebookItem.subject.id},
          data: {isRead: true},
        })
      );
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(1);
    });

    it('removes an archived item from the inbox and restores it from Archived', async () => {
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      const actions = {name: `Actions for ${notebookItem.subject.title}`};
      const item = {name: notebookItem.subject.title};
      await userEvent.click(await screen.findByRole('button', actions));
      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [issueItem, readNotebookItem],
      });
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Archive'}));

      expect(await screen.findByText('Archived 1 item')).toBeInTheDocument();
      expect(updateRequest).toHaveBeenCalledWith(
        inboxPath,
        expect.objectContaining({
          query: {id: [notebookItem.id]},
          data: {isArchived: true},
        })
      );
      expect(screen.queryByRole('link', item)).not.toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({is_archived: 'true'})],
        body: [{...notebookItem, isArchived: true}],
      });
      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Archived'}));
      await userEvent.keyboard('{Escape}');

      await userEvent.click(await screen.findByRole('button', actions));
      MockApiClient.addMockResponse({url: inboxPath, body: []});
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Restore'}));

      expect(await screen.findByText('Restored 1 item')).toBeInTheDocument();
      expect(updateRequest).toHaveBeenCalledWith(
        inboxPath,
        expect.objectContaining({
          query: {id: [notebookItem.id]},
          data: {isArchived: false},
        })
      );
      expect(screen.queryByRole('link', item)).not.toBeInTheDocument();
    });
  });

  describe('bulk actions', () => {
    it('selects and deselects all items', async () => {
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      const selectAll = await screen.findByRole('checkbox', {name: 'Select all'});
      await screen.findByRole('link', {name: /Checkout latency regression/});
      expect(
        screen.queryByRole('button', {name: 'Mark as read'})
      ).not.toBeInTheDocument();

      await userEvent.click(selectAll);

      expect(selectAll).toBeChecked();
      expect(screen.getByText('3 selected')).toBeInTheDocument();
      expect(
        screen.getByRole('checkbox', {name: 'Select Checkout latency regression'})
      ).toBeChecked();
      expect(screen.getByRole('button', {name: 'Mark as read'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Archive'})).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Filters, Me'})).not.toBeInTheDocument();

      await userEvent.click(selectAll);

      expect(selectAll).not.toBeChecked();
      expect(
        screen.queryByRole('button', {name: 'Mark as read'})
      ).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Filters, Me'})).toBeInTheDocument();
    });

    it('marks the selected items as read', async () => {
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      await userEvent.click(
        await screen.findByRole('checkbox', {
          name: 'Select OperationalError: could not connect to server',
        })
      );
      expect(screen.getByText('1 selected')).toBeInTheDocument();
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(2);

      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [issueItem, asRead(notebookItem), readNotebookItem],
      });
      await userEvent.click(screen.getByRole('button', {name: 'Mark as read'}));

      expect(updateRequest).toHaveBeenCalledWith(
        '/organizations/org-slug/inbox/',
        expect.objectContaining({method: 'PUT', query: {id: ['2']}, data: {isRead: true}})
      );
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(1);
      expect(screen.queryByText('1 selected')).not.toBeInTheDocument();
    });

    it('archives the selected page and shows the remaining items', async () => {
      const archiveRequest = MockApiClient.addMockResponse({
        url: inboxPath,
        method: 'PUT',
        body: {updatedCount: 2},
      });
      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [issueItem, notebookItem],
        headers: {
          Link: `<http://localhost/?cursor=${encodeURIComponent(NEXT_CURSOR)}>; rel="next"; results="true"; cursor="${NEXT_CURSOR}"`,
        },
      });
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      await screen.findByRole('link', {name: /TypeError: Cannot read properties/});
      MockApiClient.addMockResponse({url: inboxPath, body: [readNotebookItem]});
      await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));
      await userEvent.click(screen.getByRole('button', {name: 'Archive'}));

      expect(await screen.findByText('Archived 2 items')).toBeInTheDocument();
      expect(archiveRequest).toHaveBeenCalledWith(
        inboxPath,
        expect.objectContaining({
          query: {id: [issueItem.id, notebookItem.id]},
          data: {isArchived: true},
        })
      );
      expect(
        await screen.findByRole('link', {name: readNotebookItem.subject.title})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('link', {name: issueItem.subject.title})
      ).not.toBeInTheDocument();
    });
  });

  describe('filters', () => {
    async function openSubmenu(name: string) {
      await userEvent.hover(screen.getByRole('menuitem', {name}));
      await screen.findByRole('menu', {name});
    }

    it('defaults to Me and remembers a different recipient until Me is selected again', async () => {
      const personalRequest = MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({recipient: ['user']})],
        body: [issueItem],
      });
      const filteredRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [MockApiClient.matchQuery({recipient: ['team']})],
        body: [notebookItem],
      });

      const firstVisit = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Recipient');
      expect(screen.getByRole('menuitemcheckbox', {name: 'Me'})).toBeChecked();
      expect(screen.getByRole('menuitemcheckbox', {name: 'My teams'})).not.toBeChecked();
      expect(personalRequest).toHaveBeenCalled();
      expect(firstVisit.router.location.query).toEqual({});
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'My teams'}));
      await waitFor(() =>
        expect(firstVisit.router.location.query).toEqual({recipient: 'all'})
      );
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Me'}));
      await userEvent.keyboard('{Escape}{Escape}');

      expect(
        await screen.findByRole('link', {name: notebookItem.subject.title})
      ).toBeInTheDocument();
      expect(filteredRequest).toHaveBeenCalled();
      expect(firstVisit.router.location.query).toEqual({recipient: 'team'});
      expect(
        screen.queryByRole('link', {name: /TypeError: Cannot read properties/})
      ).not.toBeInTheDocument();

      firstVisit.unmount();
      const {router, unmount} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      await userEvent.click(
        await screen.findByRole('button', {name: 'Filters, My teams'})
      );
      await openSubmenu('Recipient');
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Me'}));
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'My teams'}));

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({});

      unmount();
      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});
      expect(
        await screen.findByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Filters, Me'})).toBeInTheDocument();
    });

    it.each([{recipient: 'all'}, {recipient: ['user', 'team']}])(
      'opens a link for both personal and team updates with recipient $recipient',
      async ({recipient}) => {
        const allRecipientsRequest = MockApiClient.addMockResponse({
          url: inboxPath,
          match: [MockApiClient.matchQuery({recipient: undefined})],
          body: [issueItem, notebookItem],
        });
        render(<Inbox />, {
          organization,
          initialRouterConfig: {
            ...INBOX_ROUTER_CONFIG,
            location: {pathname: inboxPath, query: {recipient}},
          },
        });

        await screen.findByRole('link', {name: notebookItem.subject.title});
        expect(allRecipientsRequest).toHaveBeenCalled();
        await userEvent.click(
          screen.getByRole('button', {name: 'Filters, Me & my teams'})
        );
        await openSubmenu('Recipient');
        expect(screen.getAllByRole('menuitemcheckbox', {checked: true})).toHaveLength(2);
      }
    );

    it('shows no items when both recipients are unchecked', async () => {
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Recipient');
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Me'}));

      expect(await screen.findByText('No items match these filters')).toBeInTheDocument();
      await waitFor(() => expect(router.location.query).toEqual({recipient: ''}));
      expect(screen.getByRole('menuitemcheckbox', {name: 'Me'})).not.toBeChecked();
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Me'}));
      expect(
        await screen.findByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();
      await waitFor(() => expect(router.location.query).toEqual({}));
    });

    it('restores the unread inbox after changing the recipient in Archived', async () => {
      const firstVisit = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Unread'}));
      await waitFor(() =>
        expect(firstVisit.router.location.query).toEqual({status: 'unread'})
      );
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Archived'}));
      await openSubmenu('Recipient');
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'My teams'}));
      await userEvent.click(screen.getByRole('menuitemcheckbox', {name: 'Me'}));
      await waitFor(() =>
        expect(firstVisit.router.location.query).toEqual({
          archived: 'true',
          recipient: 'team',
        })
      );

      firstVisit.unmount();
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });
      await waitFor(() => expect(router.location.query).toEqual({status: 'unread'}));
    });

    it('keeps the saved subject filter when opening a link with different filters', async () => {
      localStorage.setItem(
        `universal-inbox-filters:${organization.id}:${UserFixture().id}`,
        JSON.stringify('?subjectType=notebook')
      );

      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {pathname: inboxPath, query: {recipient: 'user'}},
        },
      });

      expect(
        await screen.findByRole('button', {name: 'Filters, Me'})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({recipient: 'user'});
      expect(
        await screen.findByRole('link', {name: notebookItem.subject.title})
      ).toHaveAttribute(
        'href',
        `${inboxPath}notebook/${notebookItem.subject.id}/?recipient=user`
      );

      router.navigate(`${inboxPath}?referrer=sidebar#activity`);
      await userEvent.click(await screen.findByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      expect(screen.getByRole('menuitemcheckbox', {name: 'Investigation'})).toBeChecked();
      expect(screen.getByRole('menuitemcheckbox', {name: 'Issue'})).not.toBeChecked();
      expect(router.location.query).toEqual({
        subjectType: 'notebook',
        referrer: 'sidebar',
      });
      expect(router.location.hash).toBe('#activity');
      expect(router.historyAction).toBe('REPLACE');
    });

    it('toggles notification groups while preserving individual event types from shared links', async () => {
      const mentionedTypes = [
        'issue.user_mentioned',
        'issue.team_mentioned',
        'notebook.user_mentioned',
        'notebook.team_mentioned',
      ];
      const filteredRequest = MockApiClient.addMockResponse({
        url: inboxPath,
        match: [
          MockApiClient.matchQuery({
            event_type: ['issue.user_assigned', ...mentionedTypes],
          }),
        ],
        body: [issueItem, notebookItem],
      });
      MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({event_type: mentionedTypes})],
        body: [notebookItem],
      });

      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {pathname: inboxPath, query: {eventType: 'issue.user_assigned'}},
        },
      });

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Notification type');
      expect(
        screen.getAllByRole('menuitemcheckbox').map(option => option.textContent)
      ).toEqual(['Assigned or added', 'Mentioned', 'Completed', 'PR ready']);
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Mentioned', checked: false})
      );
      await waitFor(() => expect(filteredRequest).toHaveBeenCalled());
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Assigned or added', checked: true})
      );
      await userEvent.keyboard('{Escape}{Escape}');

      await waitFor(() =>
        expect(
          screen.queryByRole('link', {name: issueItem.subject.title})
        ).not.toBeInTheDocument()
      );
      expect(
        screen.getByRole('link', {name: notebookItem.subject.title})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({eventType: mentionedTypes});
    });

    it('filters unread items and removes a viewed item from that list', async () => {
      const unreadRequest = MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({is_read: 'false'})],
        body: [issueItem, notebookItem],
      });
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      expect(
        screen.getByRole('menuitemradio', {name: 'Inbox', checked: true})
      ).toBeInTheDocument();
      await openSubmenu('Notification type');
      expect(screen.getAllByRole('menuitemcheckbox', {checked: true})).toHaveLength(4);
      await userEvent.keyboard('{ArrowLeft}');
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Unread'}));
      await userEvent.keyboard('{Escape}');
      await waitFor(() => expect(unreadRequest).toHaveBeenCalled());
      expect(
        screen.queryByRole('link', {name: readNotebookItem.subject.title})
      ).not.toBeInTheDocument();

      const item = await screen.findByRole('link', {name: notebookItem.subject.title});
      MockApiClient.addMockResponse({
        url: inboxPath,
        match: [MockApiClient.matchQuery({is_read: 'false'})],
        body: [issueItem],
      });
      await userEvent.click(item);
      await expectMarkedRead(notebookItem.subject);
      expect(router.location.query).toEqual({status: 'unread'});
      expect(
        screen.queryByRole('link', {name: notebookItem.subject.title})
      ).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Inbox'}));
      expect(
        await screen.findByRole('link', {name: readNotebookItem.subject.title})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({});
    });

    it('keeps an empty checkbox selection distinct from all subjects', async () => {
      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: INBOX_ROUTER_CONFIG,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Issue', checked: true})
      );
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Investigation', checked: true})
      );
      await userEvent.keyboard('{Escape}{Escape}');

      expect(await screen.findByText('No items match these filters')).toBeInTheDocument();
      await waitFor(() => expect(router.location.query).toEqual({subjectType: ''}));
      await userEvent.click(screen.getByRole('button', {name: 'Clear filters'}));
      expect(
        await screen.findByRole('link', {name: issueItem.subject.title})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({});
    });

    it('loads filters from the url and removes them', async () => {
      const filteredRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [MockApiClient.matchQuery({subject_type: ['notebook']})],
        body: [notebookItem],
      });

      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {
            pathname: '/organizations/org-slug/inbox/',
            query: {subjectType: 'notebook'},
          },
        },
      });

      expect(
        await screen.findByRole('link', {
          name: /OperationalError: could not connect to server/,
        })
      ).toBeInTheDocument();
      expect(filteredRequest).toHaveBeenCalled();

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Issue', checked: false})
      );
      await userEvent.keyboard('{Escape}{Escape}');

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({});
    });

    it('marks a viewed item as read in lists for other filters', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [MockApiClient.matchQuery({subject_type: ['notebook']})],
        body: [notebookItem, readNotebookItem],
      });

      render(<Inbox />, {organization, initialRouterConfig: INBOX_ROUTER_CONFIG});

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(2);

      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Issue', checked: true})
      );
      await userEvent.keyboard('{Escape}{Escape}');
      await waitFor(() =>
        expect(
          screen.queryByRole('link', {name: /TypeError: Cannot read properties/})
        ).not.toBeInTheDocument()
      );

      MockApiClient.addMockResponse({
        url: inboxPath,
        body: [asRead(notebookItem), readNotebookItem],
      });
      await userEvent.click(
        screen.getByRole('link', {name: /OperationalError: could not connect to server/})
      );
      await expectMarkedRead(notebookItem.subject);

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        body: [issueItem, {...notebookItem, isUnread: false}, readNotebookItem],
      });
      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      await userEvent.click(
        screen.getByRole('menuitemcheckbox', {name: 'Issue', checked: false})
      );
      await userEvent.keyboard('{Escape}{Escape}');

      // The cached unfiltered list is shown before it is refetched
      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(screen.getAllByTestId('unread-inbox-item-indicator')).toHaveLength(1);
      expect(updateRequest).toHaveBeenCalledTimes(1);
    });

    it('shows an empty state when no items match the filters', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [MockApiClient.matchQuery({event_type: ['issue.user_assigned']})],
        body: [],
      });

      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {
            pathname: '/organizations/org-slug/inbox/',
            query: {eventType: 'issue.user_assigned'},
          },
        },
      });

      expect(await screen.findByText('No items match these filters')).toBeInTheDocument();
      expect(screen.queryByText('Assigned or added')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Clear filters'}));

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(router.location.query).toEqual({});
    });

    it('keeps the organization, filters, query and fragment when following a subdomain item URL', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [
          MockApiClient.matchQuery({subject_type: ['notebook'], recipient: ['team']}),
        ],
        body: [
          {
            ...notebookItem,
            url: 'https://org-slug.sentry.example.com/inbox/notebook/1000210/?comment=1#comment-1',
          },
        ],
      });

      const {router} = render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {
            pathname: '/organizations/org-slug/inbox/',
            query: {subjectType: 'notebook', recipient: 'team', project: '1'},
          },
        },
      });

      const item = await screen.findByRole('link', {
        name: /OperationalError: could not connect to server/,
      });
      expect(item).toHaveAttribute(
        'href',
        '/organizations/org-slug/inbox/notebook/1000210/?comment=1&recipient=team&subjectType=notebook#comment-1'
      );

      await userEvent.click(item);

      expect(router.location.hash).toBe('#comment-1');
      expect(router.location.query).toEqual({
        comment: '1',
        recipient: 'team',
        subjectType: 'notebook',
      });
      await expectMarkedRead(notebookItem.subject);
    });

    it('ignores unknown filter values in the url', async () => {
      const defaultRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/inbox/',
        match: [
          MockApiClient.matchQuery({
            subject_type: undefined,
            event_type: undefined,
            recipient: ['user'],
          }),
        ],
        body: [issueItem],
      });

      render(<Inbox />, {
        organization,
        initialRouterConfig: {
          ...INBOX_ROUTER_CONFIG,
          location: {
            pathname: '/organizations/org-slug/inbox/',
            query: {subjectType: 'bogus', recipient: 'bogus'},
          },
        },
      });

      expect(
        await screen.findByRole('link', {name: /TypeError: Cannot read properties/})
      ).toBeInTheDocument();
      expect(defaultRequest).toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', {name: 'Filters, Me'}));
      await openSubmenu('Subject');
      expect(screen.getAllByRole('menuitemcheckbox', {checked: true})).toHaveLength(2);
    });
  });

  describe('layout', () => {
    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('returns to the list with the same filters in a narrow container', async () => {
      jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(800);
      mockIssuePreviewRequests(issueItem.subject.id);

      // The Inbox reads its layout from the nearest query container, which is #main in the app.
      const {router} = render(
        <Container containerType="inline-size">
          <Inbox />
        </Container>,
        {
          organization,
          initialRouterConfig: {
            ...INBOX_ROUTER_CONFIG,
            location: {pathname: inboxPath, query: {subjectType: 'issue'}},
          },
        }
      );

      await userEvent.click(
        await screen.findByRole('link', {name: issueItem.subject.title})
      );
      expect(
        await screen.findByRole('heading', {name: 'Issue, TypeError'})
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Back to inbox'}));

      expect(router.location.pathname).toBe(inboxPath);
      expect(router.location.query).toEqual({subjectType: 'issue'});
      expect(
        screen.queryByRole('button', {name: 'Back to inbox'})
      ).not.toBeInTheDocument();
    });
  });

  it('renders not found without the feature flag', () => {
    const inboxRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/inbox/',
      body: [notebookItem],
    });

    render(<Inbox />, {
      organization: OrganizationFixture(),
      initialRouterConfig: INBOX_ROUTER_CONFIG,
    });

    expect(
      screen.queryByText('OperationalError: could not connect to server')
    ).not.toBeInTheDocument();
    expect(inboxRequest).not.toHaveBeenCalled();
  });
});
