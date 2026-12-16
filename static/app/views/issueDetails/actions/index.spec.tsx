import {Fragment} from 'react';
import {EventStacktraceExceptionFixture} from 'sentry-fixture/eventStacktraceException';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ReleaseFixture} from 'sentry-fixture/release';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

jest.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({count}: {count: number}) => {
    const virtualItems = Array.from({length: count}, (_, index) => ({
      key: index,
      index,
      start: index * 48,
      size: 48,
      lane: 0,
    }));
    return {
      getVirtualItems: () => virtualItems,
      getTotalSize: () => count * 48,
      measureElement: jest.fn(),
      measure: jest.fn(),
      scrollToIndex: jest.fn(),
    };
  },
}));

import {GlobalModal} from '@sentry/scraps/modal';
import * as modalActions from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {
  CMDKCollection,
  CommandPaletteProvider,
  type CMDKActionData,
} from 'sentry/components/commandPalette/ui/cmdk';
import type {CollectionTreeNode} from 'sentry/components/commandPalette/ui/collection';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {CommandPaletteHotkeys} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {GroupStatus, IssueCategory, PriorityLevel, type Group} from 'sentry/types/group';
import * as analytics from 'sentry/utils/analytics';
import {getMessage, getTitle} from 'sentry/utils/events';
import {GroupActions} from 'sentry/views/issueDetails/actions';
import {useGroup} from 'sentry/views/issueDetails/useGroup';

const project = ProjectFixture({
  id: '2448',
  name: 'project name',
  slug: 'project',
  teams: [TeamFixture({id: '3', slug: 'frontend', name: 'Frontend'})],
});

const group = GroupFixture({id: '1337', issueCategory: IssueCategory.ERROR, project});

const issuePlatformGroup = GroupFixture({
  id: '1338',
  issueCategory: IssueCategory.FEEDBACK,
  project,
});

const organization = OrganizationFixture({id: '4660', slug: 'org'});

function CommandPaletteTree({
  onTree,
}: {
  onTree: (tree: Array<CollectionTreeNode<CMDKActionData>>) => void;
}) {
  const store = CMDKCollection.useStore();
  onTree(store.tree());
  return null;
}

function SlotOutlets() {
  return (
    <div style={{display: 'none'}}>
      <CommandPaletteSlot.Outlet name="task">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
      <CommandPaletteSlot.Outlet name="page">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
      <CommandPaletteSlot.Outlet name="global">
        {p => <div {...p} />}
      </CommandPaletteSlot.Outlet>
    </div>
  );
}

describe('GroupActions', () => {
  const analyticsSpy = jest.spyOn(analytics, 'trackAnalytics');

  beforeEach(() => {
    toast.dismiss();
    ConfigStore.init();
    ProjectsStore.reset();
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events//owners/`,
      body: {owners: [], rules: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/autofix/setup/`,
      body: {
        billing: null,
        integration: {ok: false, reason: null},
        seerReposLinked: false,
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/autofix/`,
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/onboarding-check/`,
      body: {isSeerConfigured: false},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/coding-agents/`,
      body: {integrations: []},
    });
  });
  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  describe('render()', () => {
    it('renders correctly', async () => {
      render(<GroupActions group={group} project={project} event={null} />, {
        organization,
      });
      expect(await screen.findByRole('button', {name: 'Resolve'})).toBeInTheDocument();
    });
  });

  describe('subscribing', () => {
    let issuesApi: any;
    beforeEach(() => {
      issuesApi = MockApiClient.addMockResponse({
        url: '/projects/org/project/issues/',
        method: 'PUT',
        body: GroupFixture({isSubscribed: false}),
      });
    });

    it('can subscribe', async () => {
      render(<GroupActions group={group} project={project} event={null} />, {
        organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'Subscribe'}));

      expect(issuesApi).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {isSubscribed: true}})
      );
    });
  });

  describe('bookmarking', () => {
    let issuesApi: any;

    beforeEach(() => {
      issuesApi = MockApiClient.addMockResponse({
        url: '/projects/org/project/issues/',
        method: 'PUT',
        body: GroupFixture({isBookmarked: false}),
      });
    });

    it('can bookmark', async () => {
      render(<GroupActions group={group} project={project} event={null} />, {
        organization,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));

      const bookmark = await screen.findByTestId('bookmark');
      await userEvent.click(bookmark);

      expect(issuesApi).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {isBookmarked: true}})
      );
    });
  });

  describe('impact assessment', () => {
    const organizationWithImpactAssessment = OrganizationFixture({
      ...organization,
      features: ['seer-impact-assessment'],
    });

    it('is hidden without the feature', async () => {
      render(<GroupActions group={group} project={project} event={null} />, {
        organization,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));

      expect(
        screen.queryByRole('menuitemradio', {name: /Assess impact/})
      ).not.toBeInTheDocument();
    });

    it('starts an impact assessment and shows the internal feature badge', async () => {
      const request = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${group.id}/impact/assess/`,
        method: 'POST',
        body: {runId: '8a8551a0-2ace-4b70-ae23-1cc670df5abc'},
      });
      render(<GroupActions group={group} project={project} event={null} />, {
        organization: organizationWithImpactAssessment,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));
      expect(screen.getByLabelText('alpha')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('menuitemradio', {name: /Assess impact/}));

      expect(await screen.findByText('Starting impact assessment…')).toBeInTheDocument();
      await waitFor(() => expect(request).toHaveBeenCalled());
      expect(screen.queryByText('Impact assessment started')).not.toBeInTheDocument();
    });

    it('shows an error when the impact assessment cannot be started', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${group.id}/impact/assess/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Internal error'},
      });
      render(<GroupActions group={group} project={project} event={null} />, {
        organization: organizationWithImpactAssessment,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));
      await userEvent.click(screen.getByRole('menuitemradio', {name: /Assess impact/}));

      expect(
        await screen.findByText('Unable to start impact assessment')
      ).toBeInTheDocument();
    });
  });

  describe('reprocessing', () => {
    it('renders ReprocessAction component if org has native exception event', async () => {
      const event = EventStacktraceExceptionFixture({platform: 'native'});

      render(<GroupActions group={group} project={project} event={event} />, {
        organization,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));

      const reprocessActionButton = await screen.findByTestId('reprocess');
      expect(reprocessActionButton).toBeInTheDocument();
    });

    it('open dialog by clicking on the ReprocessAction component', async () => {
      const event = EventStacktraceExceptionFixture({platform: 'native'});

      render(<GroupActions group={group} project={project} event={event} />, {
        organization,
      });

      const onReprocessEventFunc = jest.spyOn(modalActions, 'openModal');

      await userEvent.click(screen.getByLabelText('More Actions'));

      const reprocessActionButton = await screen.findByTestId('reprocess');
      expect(reprocessActionButton).toBeInTheDocument();
      await userEvent.click(reprocessActionButton);
      await waitFor(() => expect(onReprocessEventFunc).toHaveBeenCalled());
    });
  });

  describe('add inbound filter', () => {
    const filterOrg = OrganizationFixture({
      ...organization,
      features: [
        'inbound-filters-v2',
        'inbound-filters-v2-ui',
        'inbound-filters-in-product-flows',
      ],
      access: [...organization.access, 'project:write'],
    });
    const filterProject = ProjectFixture({
      ...project,
      features: ['custom-inbound-filters'],
    });
    const event = EventStacktraceExceptionFixture({
      title: 'Error: an error occurred',
      release: ReleaseFixture({version: '2.41.0'}),
      user: {ip_address: '203.0.113.7', geo: {country_code: 'US'}},
    });
    const createUrl = `/projects/${filterOrg.slug}/${project.slug}/custom-inbound-filters/`;

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/releases/`,
        body: [],
      });
    });

    it('opens the filter modal with conditions from the event and saves the rest', async () => {
      const createMock = MockApiClient.addMockResponse({
        url: createUrl,
        method: 'POST',
        body: {},
      });
      MockApiClient.addMockResponse({url: createUrl, body: []});

      render(
        <Fragment>
          <GlobalModal />
          <GroupActions
            group={group}
            project={filterProject}

            event={event}
          />
        </Fragment>,
        {organization: filterOrg}
      );

      await userEvent.click(screen.getByLabelText('More Actions'));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Add Inbound Filter'})
      );

      const modal = await screen.findByRole('dialog');
      expect(within(modal).getByText('Create Custom Filter')).toBeInTheDocument();
      expect(within(modal).getByRole('textbox', {name: 'Name'})).toHaveValue(
        'Error: an error occurred'
      );
      expect(
        within(modal).getByRole('row', {name: 'error_type:Error'})
      ).toBeInTheDocument();
      expect(
        within(modal).getByRole('row', {name: 'error_message:"an error occurred"'})
      ).toBeInTheDocument();
      expect(
        within(modal).getByRole('row', {name: 'geo_country_code:US'})
      ).toBeInTheDocument();
      expect(
        within(modal).getByRole('row', {name: 'release:2.41.0'})
      ).toBeInTheDocument();
      expect(
        within(modal).getByRole('row', {name: 'ip_address:203.0.113.7'})
      ).toBeInTheDocument();

      await userEvent.click(
        within(modal).getByRole('button', {name: 'Remove filter: ip_address'})
      );
      await userEvent.click(within(modal).getByRole('button', {name: 'Create Filter'}));

      await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1));
      expect(createMock.mock.calls[0][1].data).toEqual({
        name: 'Error: an error occurred',
        dataType: 'error',
        conditions: [
          {type: 'error_type', operator: 'equals', value: ['Error']},
          {type: 'error_message', operator: 'equals', value: ['an error occurred']},
          {type: 'geo_country_code', operator: 'equals', value: ['US']},
          {type: 'release', operator: 'equals', value: ['2.41.0']},
        ],
      });
      expect(analyticsSpy).toHaveBeenCalledWith(
        'issue_details.action_clicked',
        expect.objectContaining({action_type: 'add_inbound_filter'})
      );
    });

    it('disables the action when the plan lacks custom inbound filters', async () => {
      render(<GroupActions group={group} project={project} event={event} />, {
        organization: filterOrg,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));
      expect(
        await screen.findByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).toHaveAttribute('aria-disabled', 'true');
      expect(
        screen.getByText('Your plan does not include custom inbound filters')
      ).toBeInTheDocument();
    });

    it('hides the action without the in-product flows flag', async () => {
      render(<GroupActions group={group} project={project} event={event} />, {
        organization: OrganizationFixture({
          ...filterOrg,
          features: ['inbound-filters-v2', 'inbound-filters-v2-ui'],
        }),
      });

      await userEvent.click(screen.getByLabelText('More Actions'));
      expect(
        await screen.findByRole('menuitemradio', {name: 'Delete'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    it('hides the action while no event is shown', async () => {
      render(<GroupActions group={group} project={project} event={null} />, {
        organization: filterOrg,
      });

      await userEvent.click(screen.getByLabelText('More Actions'));
      expect(
        await screen.findByRole('menuitemradio', {name: 'Delete'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    describe('in the command palette', () => {
      beforeEach(() => {
        ConfigStore.set('user', UserFixture({id: '1', name: 'Test User'}));
        MockApiClient.addMockResponse({
          url: `/projects/${filterOrg.slug}/${project.slug}/events/${event.id}/owners/`,
          body: {owners: [], rule: null, rules: []},
        });
      });

      async function openCommandPalette() {
        await userEvent.keyboard('{Control>}k{/Control}');
        await screen.findByRole('searchbox', {name: 'Search commands'}, {timeout: 5000});
      }

      it('opens the filter modal drafted from the event', async () => {
        MockApiClient.addMockResponse({url: createUrl, body: []});
        render(
          <Fragment>
            <CommandPaletteHotkeys />
            <GlobalModal />
            <GroupActions group={group} project={filterProject} event={event} />
            <SlotOutlets />
          </Fragment>,
          {organization: filterOrg}
        );

        await openCommandPalette();
        await userEvent.click(
          await screen.findByRole('option', {name: 'Add Inbound Filter'})
        );

        expect(await screen.findByText('Create Custom Filter')).toBeInTheDocument();
        expect(screen.getByRole('row', {name: 'error_type:Error'})).toBeInTheDocument();
      });

      it.each([
        {
          case: 'without the in-product flows flag',
          org: OrganizationFixture({
            ...filterOrg,
            features: ['inbound-filters-v2', 'inbound-filters-v2-ui'],
          }),
          actionProject: filterProject,
        },
        {
          case: 'when the plan lacks custom inbound filters',
          org: filterOrg,
          actionProject: project,
        },
        {
          case: 'without project write access',
          org: OrganizationFixture({
            ...filterOrg,
            access: organization.access.filter(scope => scope !== 'project:write'),
          }),
          actionProject: filterProject,
        },
      ])('hides the action $case', async ({org, actionProject}) => {
        render(
          <Fragment>
            <CommandPaletteHotkeys />
            <GlobalModal />
            <GroupActions group={group} project={actionProject} event={event} />
            <SlotOutlets />
          </Fragment>,
          {organization: org}
        );

        await openCommandPalette();

        // Wait for a sibling action so the absence check runs against the
        // loaded list rather than passing before the actions render.
        expect(await screen.findByRole('option', {name: 'Archive'})).toBeInTheDocument();
        expect(
          screen.queryByRole('option', {name: 'Add Inbound Filter'})
        ).not.toBeInTheDocument();
      });
    });
  });

  describe('merge by ID', () => {
    const org = OrganizationFixture({...organization, features: ['issue-merge-by-id']});
    const other = GroupFixture({id: '42', shortId: 'WEB-2', project});
    const initialPath = `/organizations/${org.slug}/issues/${group.id}/`;

    it.each([
      {name: 'follows the other issue when it survives', parent: other.id},
      {name: 'stays on the current issue when it survives', parent: group.id},
      {name: 'stays on the current issue when the merge fails', parent: null},
    ])('$name', async ({parent}) => {
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/shortids/WEB-2/`,
        body: {group: other},
      });
      const merge = MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'PUT',
        statusCode: parent ? 200 : 400,
        body: parent ? {merge: {parent}} : {detail: 'Cannot merge issues'},
      });
      const {router} = render(
        <Fragment>
          <GlobalModal />
          <GroupActions group={group} project={project} event={null} showMerge />
        </Fragment>,
        {
          organization: org,
          initialRouterConfig: {
            location: {pathname: initialPath, query: {environment: 'production'}},
            route: '/organizations/:orgId/issues/:groupId/',
          },
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'More Actions'}));
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Merge with...'})
      );
      const dialog = within(screen.getByRole('dialog'));
      expect(dialog.getByText(group.shortId)).toBeInTheDocument();
      await userEvent.type(
        dialog.getByRole('textbox', {name: 'Merge with'}),
        other.shortId
      );
      expect(await dialog.findByText(other.shortId)).toBeInTheDocument();
      expect(merge).not.toHaveBeenCalled();
      await userEvent.click(dialog.getByRole('button', {name: 'Merge'}));

      expect(merge).toHaveBeenCalledWith(
        `/projects/${org.slug}/${project.slug}/issues/`,
        expect.objectContaining({
          query: expect.objectContaining({id: [group.id, other.id]}),
          data: {merge: 1},
        })
      );
      expect(
        await screen.findByText(
          parent ? 'Merged 2 Issues' : 'Unable to merge events. Please try again.'
        )
      ).toBeInTheDocument();
      if (parent === other.id) {
        await waitFor(() =>
          expect(router.location.pathname).toBe(`/organizations/${org.slug}/issues/42/`)
        );
      } else {
        expect(router.location.pathname).toBe(initialPath);
        expect(router.location.query).toEqual({environment: 'production'});
      }
    });

    it.each([
      {name: 'without the flag', org: organization, issue: group, showMerge: true},
      {name: 'in inbox previews', org, issue: group, showMerge: false},
      {name: 'for unsupported issues', org, issue: issuePlatformGroup, showMerge: true},
    ])('hides Merge with... $name', async ({org: actionOrg, issue, showMerge}) => {
      render(
        <GroupActions
          group={issue}
          project={project}
          event={null}
          showMerge={showMerge}
        />,
        {organization: actionOrg}
      );

      await userEvent.click(screen.getByRole('button', {name: 'More Actions'}));
      expect(
        await screen.findByRole('menuitemradio', {name: 'Bookmark'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Merge with...'})
      ).not.toBeInTheDocument();
    });

    it('opens the same dialog from the command palette', async () => {
      ConfigStore.set('user', UserFixture());
      render(
        <Fragment>
          <CommandPaletteHotkeys />
          <GlobalModal />
          <GroupActions group={group} project={project} event={null} showMerge />
          <SlotOutlets />
        </Fragment>,
        {organization: org}
      );

      await userEvent.keyboard('{Control>}k{/Control}');
      await userEvent.click(await screen.findByRole('option', {name: 'Merge with...'}));
      expect(
        await screen.findByRole('textbox', {name: 'Merge with'})
      ).toBeInTheDocument();
      expect(screen.getByText(group.shortId)).toBeInTheDocument();
    });
  });

  describe('delete', () => {
    it('opens delete confirm modal from more actions dropdown', async () => {
      const org = OrganizationFixture({
        ...organization,
        access: [...organization.access, 'event:admin'],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'PUT',
        body: {},
      });
      const deleteMock = MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'DELETE',
        body: {},
      });
      const initialRouterConfig = {
        location: {pathname: `/organizations/${org.slug}/issues/${group.id}/`},
        route: '/organizations/:orgId/issues/:groupId/',
      };
      const {router} = render(
        <Fragment>
          <GlobalModal />
          <GroupActions group={group} project={project} event={null} />
        </Fragment>,
        {organization: org, initialRouterConfig}
      );

      await userEvent.click(screen.getByLabelText('More Actions'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Delete'}));

      const modal = screen.getByRole('dialog');
      expect(
        within(modal).getByText(/Deleting this issue is permanent/)
      ).toBeInTheDocument();

      await userEvent.click(within(modal).getByRole('button', {name: 'Delete'}));

      expect(deleteMock).toHaveBeenCalled();
      expect(router.location).toEqual(
        expect.objectContaining({
          pathname: `/organizations/${org.slug}/issues/`,
          query: {project: project.id},
        })
      );
    });

    it('does not report success or navigate when deletion fails', async () => {
      const org = OrganizationFixture({
        ...organization,
        access: [...organization.access, 'event:admin'],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'DELETE',
        statusCode: 500,
      });
      const initialPath = `/organizations/${org.slug}/issues/${group.id}/`;
      const {router} = render(
        <Fragment>
          <GlobalModal />
          <GroupActions group={group} project={project} event={null} />
        </Fragment>,
        {
          organization: org,
          initialRouterConfig: {
            location: {pathname: initialPath},
            route: '/organizations/:orgId/issues/:groupId/',
          },
        }
      );

      await userEvent.click(screen.getByLabelText('More Actions'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Delete'}));
      await userEvent.click(
        within(screen.getByRole('dialog')).getByRole('button', {name: 'Delete'})
      );

      expect(
        await screen.findByText('Unable to delete events. Please try again.')
      ).toBeInTheDocument();
      expect(screen.queryByText('Issue deleted')).not.toBeInTheDocument();
      expect(router.location.pathname).toBe(initialPath);
    });

    it('delete for issue platform', async () => {
      const org = OrganizationFixture({
        ...organization,
        access: [...organization.access, 'event:admin'],
      });
      MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'PUT',
        body: {},
      });
      const deleteMock = MockApiClient.addMockResponse({
        url: `/projects/${org.slug}/${project.slug}/issues/`,
        method: 'DELETE',
        body: {},
      });
      const initialRouterConfig = {
        location: {
          pathname: `/organizations/${org.slug}/issues/${issuePlatformGroup.id}/`,
        },
        route: '/organizations/:orgId/issues/:groupId/',
      };
      const {router} = render(
        <Fragment>
          <GlobalModal />
          <GroupActions
            group={issuePlatformGroup}
            project={project}

            event={null}
          />
        </Fragment>,
        {organization: org, initialRouterConfig}
      );

      await userEvent.click(screen.getByLabelText('More Actions'));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Delete'}));

      const modal = screen.getByRole('dialog');
      expect(
        within(modal).getByText(/Deleting this issue is permanent/)
      ).toBeInTheDocument();

      await userEvent.click(within(modal).getByRole('button', {name: 'Delete'}));

      expect(deleteMock).toHaveBeenCalled();
      expect(router.location).toEqual(
        expect.objectContaining({
          pathname: `/organizations/${org.slug}/issues/`,
          query: {project: project.id},
        })
      );
    });
  });

  it('resolves and unresolves issue', async () => {
    const issuesApi = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      body: {...group, status: 'resolved'},
    });

    const {rerender} = render(
      <GroupActions group={group} project={project} event={null} />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    expect(issuesApi).toHaveBeenCalledWith(
      `/projects/${organization.slug}/project/issues/`,
      expect.objectContaining({
        data: {status: 'resolved', statusDetails: {}, substatus: null},
      })
    );
    expect(analyticsSpy).toHaveBeenCalledWith(
      'issue_details.action_clicked',
      expect.objectContaining({action_type: 'resolved'})
    );

    rerender(
      <GroupActions
        group={{...group, status: GroupStatus.RESOLVED, statusDetails: {}}}
        project={project}

        event={null}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Unresolve'}));

    expect(issuesApi).toHaveBeenCalledWith(
      `/projects/${organization.slug}/project/issues/`,
      expect.objectContaining({
        data: {status: 'unresolved', statusDetails: {}, substatus: 'ongoing'},
      })
    );
  });

  it('reports the alert params from the URL when resolving', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      body: {...group, status: 'resolved'},
    });

    render(<GroupActions group={group} project={project} event={null} />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/issues/${group.id}/`,
          query: {alert_date: '1700000000000', alert_rule_id: '123', alert_type: 'email'},
        },
      },
    });

    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    expect(analyticsSpy).toHaveBeenCalledWith(
      'issue_details.action_clicked',
      expect.objectContaining({
        action_type: 'resolved',
        alert_date: '2023-11-14T22:13:20',
        alert_rule_id: '123',
        alert_type: 'email',
      })
    );
  });

  it('does not report success when resolving fails', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      statusCode: 500,
    });

    render(
      <Fragment>
        <GroupActions group={group} project={project} event={null} />
      </Fragment>,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

    expect(
      await screen.findByText('Unable to update events. Please try again.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Issue resolved')).not.toBeInTheDocument();
  });

  it('refetches group data when resolving fails', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      statusCode: 500,
    });
    const groupFetchApi = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/`,
      method: 'GET',
      body: group,
    });

    function GroupActionsWrapper() {
      const {data: groupData, isLoading} = useGroup({groupId: group.id});

      if (isLoading || !groupData) {
        return <div>Loading...</div>;
      }

      return <GroupActions group={groupData} project={project} event={null} />;
    }

    render(
      <Fragment>
        <GroupActionsWrapper />
      </Fragment>,
      {organization}
    );

    await waitFor(() => expect(groupFetchApi).toHaveBeenCalledTimes(1));
    await userEvent.click(await screen.findByRole('button', {name: 'Resolve'}));
    expect(
      await screen.findByText('Unable to update events. Please try again.')
    ).toBeInTheDocument();
    await waitFor(() => expect(groupFetchApi).toHaveBeenCalledTimes(2));
  });

  it('can archive issue', async () => {
    const issuesApi = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      body: {...group, status: 'resolved'},
    });

    render(<GroupActions group={group} project={project} event={null} />, {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'Archive'}));

    expect(issuesApi).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: {
          status: 'ignored',
          statusDetails: {},
          substatus: 'archived_until_escalating',
        },
      })
    );
    expect(analyticsSpy).toHaveBeenCalledWith(
      'issue_details.action_clicked',
      expect.objectContaining({
        action_substatus: 'archived_until_escalating',
        action_type: 'ignored',
      })
    );
  });

  it('refetches group data after resolve action using useGroup hook', async () => {
    const issuesApi = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project/issues/`,
      method: 'PUT',
      body: {...group, status: 'resolved'},
    });

    // Mock the group fetch API that useGroup hook will call
    const groupFetchApi = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${group.id}/`,
      method: 'GET',
      body: group,
    });

    function GroupActionsWrapper() {
      const {data: groupData, isLoading} = useGroup({groupId: group.id});

      if (isLoading || !groupData) {
        return <div>Loading...</div>;
      }

      return <GroupActions group={groupData} project={project} event={null} />;
    }

    render(<GroupActionsWrapper />, {organization});

    await waitFor(() => {
      expect(groupFetchApi).toHaveBeenCalledTimes(1);
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Resolve'}));

    expect(issuesApi).toHaveBeenCalledWith(
      `/projects/${organization.slug}/project/issues/`,
      expect.objectContaining({
        data: {status: 'resolved', statusDetails: {}, substatus: null},
      })
    );

    // Verify that the group is fetched a second time after the action to refresh data
    await waitFor(() => {
      expect(groupFetchApi).toHaveBeenCalledTimes(2);
    });
  });

  describe('command palette labels', () => {
    beforeEach(() => {
      ConfigStore.loadInitialData({
        user: UserFixture({id: '1', name: 'Test User'}),
      } as any);
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/users/`,
        method: 'GET',
        body: [
          UserFixture({id: '1', name: 'Test User'}),
          UserFixture({id: '2', name: 'Grace Hopper'}),
          UserFixture({id: '7', name: 'Ada Lovelace'}),
        ].map(user => ({user})),
      });
    });

    function renderWithCommandPalette(commandGroup: Group) {
      const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};
      render(
        <CommandPaletteProvider>
          <GroupActions
            group={commandGroup}
            project={project}

            event={null}
          />
          <SlotOutlets />
          <CommandPaletteTree
            onTree={tree => {
              treeRef.current = tree;
            }}
          />
        </CommandPaletteProvider>,
        {organization}
      );

      return treeRef;
    }

    it('omits stale default state text from task actions', async () => {
      const treeRef = renderWithCommandPalette(group);

      await waitFor(() => {
        expect(treeRef.current.length).toBeGreaterThan(0);
      });

      const labels = treeRef.current.flatMap(node => [
        node.display.label,
        ...node.children.map(child => child.display.label),
      ]);
      const issueTaskGroup = treeRef.current[0];

      expect(labels).toContain('Archive');
      expect(labels).toContain('Resolve');
      expect(labels).toContain('Set Priority');
      expect(labels).toContain('Assign to');
      const issueTitle = getTitle(group).title;
      const issueMessage = getMessage(group);
      expect(issueTaskGroup?.display.label).toBe(
        issueMessage && issueMessage !== issueTitle
          ? `${issueTitle}: ${issueMessage}`
          : issueTitle
      );
      expect(issueTaskGroup?.display.details).toBeUndefined();

      expect(labels).not.toContain('Resolve (Unresolved)');
      expect(labels).not.toContain('Archive (Active)');
      expect(labels).not.toContain('Assign (Unassigned)');
    });

    it('shows current priority icon and assignee when present', async () => {
      const treeRef = renderWithCommandPalette(
        GroupFixture({
          ...group,
          priority: PriorityLevel.HIGH,
          assignedTo: {
            id: '7',
            type: 'user',
            name: 'Ada Lovelace',
            email: 'ada@example.com',
          },
        })
      );

      await waitFor(() => {
        expect(treeRef.current.length).toBeGreaterThan(0);
      });

      const issueTaskGroup = treeRef.current[0];
      const labels = issueTaskGroup?.children.map(child => child.display.label) ?? [];
      const setPriorityAction = issueTaskGroup?.children.find(
        child => child.display.label === 'Set Priority'
      );
      const assignAction = issueTaskGroup?.children.find(
        child => child.display.label === 'Assign to'
      );
      const assignLabels = assignAction?.children.map(child => child.display.label) ?? [];
      const assignToMeIndex = assignLabels.indexOf('Assign to me');
      const unassignIndex = assignLabels.indexOf('Unassign from Ada Lovelace');
      const unassignAction = assignAction?.children.find(
        child => child.display.label === 'Unassign from Ada Lovelace'
      );

      expect(labels).toContain('Set Priority');
      expect(labels).toContain('Assign to');
      expect(assignLabels).toContain('Assign to me');
      expect(assignLabels).toContain('Unassign from Ada Lovelace');
      expect(assignLabels).toContain('#frontend');
      expect(unassignIndex).toBe(assignToMeIndex + 1);
      expect(unassignAction?.display.icon).toMatchObject({
        props: {actor: expect.objectContaining({name: 'Ada Lovelace'})},
      });
      expect(setPriorityAction?.display.icon).toMatchObject({props: {bars: 3}});
      expect(assignAction?.display.icon).toMatchObject({
        props: {actor: expect.objectContaining({name: 'Ada Lovelace'})},
      });
    });
  });
});
