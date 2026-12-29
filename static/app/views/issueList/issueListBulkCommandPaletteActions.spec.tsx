import {useLayoutEffect} from 'react';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {
  CMDKCollection,
  CommandPaletteProvider,
  type CMDKActionData,
} from 'sentry/components/commandPalette/ui/cmdk';
import type {CollectionTreeNode} from 'sentry/components/commandPalette/ui/collection';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {ConfigStore} from 'sentry/stores/configStore';
import {GroupStore} from 'sentry/stores/groupStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {Group} from 'sentry/types/group';
import {GroupStatus, IssueCategory, IssueType} from 'sentry/types/group';

import {IssueListBulkCommandPaletteActions} from './issueListBulkCommandPaletteActions';
import {IssueListCommandPaletteActions} from './issueListCommandPaletteActions';
import {IssueSelectionProvider, useIssueSelectionActions} from './issueSelectionContext';
import {IssueSortOptions} from './utils';

const organization = OrganizationFixture();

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

function SelectionInitializer() {
  const {setAllInQuerySelected, toggleSelectAllVisible} = useIssueSelectionActions();

  useLayoutEffect(() => {
    toggleSelectAllVisible();
    setAllInQuerySelected(true);
  }, [setAllInQuerySelected, toggleSelectAllVisible]);

  return null;
}

describe('IssueListBulkCommandPaletteActions', () => {
  beforeEach(() => {
    jest.spyOn(toast, 'loading').mockClear();
    GroupStore.reset();
    jest.mocked(toast.loading).mockClear();
    ConfigStore.loadInitialData({user: UserFixture({id: '1', name: 'Test User'})} as any);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('shows mark all actions when no issues are selected', async () => {
    const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};

    render(
      <CommandPaletteProvider>
        <IssueSelectionProvider visibleGroupIds={['1', '2']}>
          <IssueListCommandPaletteActions
            groupIds={['1', '2']}
            onActionTaken={jest.fn()}
            onQueryChange={jest.fn()}
            onSortChange={jest.fn()}
            query=""
            queryCount={10}
            selection={{
              projects: [1],
              environments: [],
              datetime: {start: null, end: null, period: null, utc: true},
            }}
            sort={IssueSortOptions.DATE}
          />
        </IssueSelectionProvider>
        <SlotOutlets />
        <CommandPaletteTree
          onTree={tree => {
            treeRef.current = tree;
          }}
        />
      </CommandPaletteProvider>,
      {organization}
    );

    await waitFor(() => {
      expect(treeRef.current.length).toBeGreaterThan(0);
    });

    const issueFeedNode = treeRef.current.find(
      node => node.display.label === 'Issues Feed'
    );
    expect(issueFeedNode).toBeDefined();

    const issueFeedLabels = issueFeedNode!.children.map(child => child.display.label);
    expect(issueFeedLabels).toContain('Filter by');
    expect(issueFeedLabels).toContain('Mark all issues as');

    const markAllNode = issueFeedNode!.children.find(
      child => child.display.label === 'Mark all issues as'
    );
    expect(markAllNode).toBeDefined();
    expect(markAllNode!.children.map(child => child.display.label)).toEqual(
      expect.arrayContaining(['Assigned to', 'Resolved', 'Archived'])
    );
  });

  it('shows resolve and archive actions when all matching issues are selected', async () => {
    GroupStore.add([
      GroupFixture({id: '1', status: GroupStatus.RESOLVED}),
      GroupFixture({id: '2', status: GroupStatus.IGNORED}),
    ]);

    const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};
    const bulkUpdateMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      method: 'PUT',
    });

    render(
      <CommandPaletteProvider>
        <IssueSelectionProvider visibleGroupIds={['1', '2']}>
          <SelectionInitializer />
          <IssueListBulkCommandPaletteActions
            groupIds={['1', '2']}
            sort={IssueSortOptions.RECOMMENDED}
            onActionTaken={jest.fn()}
            query=""
            queryCount={10}
            selection={{
              projects: [1],
              environments: ['production'],
              datetime: {start: null, end: null, period: '24h', utc: true},
            }}
          />
        </IssueSelectionProvider>
        <SlotOutlets />
        <CommandPaletteTree
          onTree={tree => {
            treeRef.current = tree;
          }}
        />
      </CommandPaletteProvider>,
      {organization}
    );
    renderGlobalModal();

    await waitFor(() => {
      expect(treeRef.current.length).toBeGreaterThan(0);
    });

    const labels = treeRef.current.flatMap(node => [
      node.display.label,
      ...node.children.map(child => child.display.label),
    ]);

    expect(labels).toContain('Resolve');
    expect(labels).toContain('Archive');

    const resolveAction = treeRef.current
      .flatMap(node => node.children)
      .find(child => child.display.label === 'Resolve' && 'onAction' in child);

    act(() => {
      if (resolveAction && 'onAction' in resolveAction) {
        resolveAction.onAction();
      }
    });
    await userEvent.click(await screen.findByRole('button', {name: 'Confirm'}));

    expect(bulkUpdateMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/issues/`,
      expect.objectContaining({
        query: {
          query: '',
          project: [1],
          environment: ['production'],
          statsPeriod: '24h',
          utc: true,
          sort: IssueSortOptions.RECOMMENDED,
        },
      })
    );
  });

  it('hides resolve when only cron issues are visible', async () => {
    GroupStore.add([
      GroupFixture({
        id: '2',
        issueCategory: IssueCategory.OUTAGE,
        issueType: IssueType.MONITOR_CHECK_IN_FAILURE,
      }),
    ]);
    const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};

    render(
      <CommandPaletteProvider>
        <IssueSelectionProvider visibleGroupIds={['2']}>
          <SelectionInitializer />
          <IssueListBulkCommandPaletteActions
            groupIds={['2']}
            sort={IssueSortOptions.DATE}
            onActionTaken={jest.fn()}
            query=""
            queryCount={100}
            selection={{
              projects: [1],
              environments: [],
              datetime: {start: null, end: null, period: '24h', utc: true},
            }}
          />
        </IssueSelectionProvider>
        <SlotOutlets />
        <CommandPaletteTree
          onTree={tree => {
            treeRef.current = tree;
          }}
        />
      </CommandPaletteProvider>,
      {organization}
    );

    await waitFor(() => {
      expect(treeRef.current.length).toBeGreaterThan(0);
    });

    const labels = treeRef.current.flatMap(node =>
      node.children.map(child => child.display.label)
    );
    expect(labels).toContain('Archive');
    expect(labels).not.toContain('Resolve');
  });

  it.each([
    [GroupStatus.UNRESOLVED, ['Assigned to', 'Resolved', 'Archived']],
    [GroupStatus.RESOLVED, ['Assigned to', 'Resolved', 'Archived']],
  ])(
    'limits mark all options when the page includes an %s cron issue',
    async (status, expectedLabels) => {
      GroupStore.add([
        GroupFixture({id: '1'}),
        GroupFixture({
          id: '2',
          issueCategory: IssueCategory.OUTAGE,
          issueType: IssueType.MONITOR_CHECK_IN_FAILURE,
          status,
        } as Partial<Group>),
      ]);
      const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};

      render(
        <CommandPaletteProvider>
          <IssueSelectionProvider visibleGroupIds={['1', '2']}>
            <IssueListCommandPaletteActions
              groupIds={['1', '2']}
              onActionTaken={jest.fn()}
              onQueryChange={jest.fn()}
              onSortChange={jest.fn()}
              query=""
              queryCount={2}
              selection={{
                projects: [1],
                environments: [],
                datetime: {start: null, end: null, period: '24h', utc: true},
              }}
              sort={IssueSortOptions.DATE}
            />
          </IssueSelectionProvider>
          <SlotOutlets />
          <CommandPaletteTree
            onTree={tree => {
              treeRef.current = tree;
            }}
          />
        </CommandPaletteProvider>,
        {organization}
      );

      await waitFor(() => {
        expect(treeRef.current.length).toBeGreaterThan(0);
      });

      const markAllLabels = treeRef.current
        .find(node => node.display.label === 'Issues Feed')
        ?.children.find(child => child.display.label === 'Mark all issues as')
        ?.children.map(child => child.display.label);
      expect(markAllLabels).toEqual(expectedLabels);
    }
  );

  it('shows a loader when marking all issues as resolved', async () => {
    const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};

    const bulkUpdateMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      method: 'PUT',
      body: [],
    });

    render(
      <CommandPaletteProvider>
        <IssueSelectionProvider visibleGroupIds={['1', '2']}>
          <IssueListCommandPaletteActions
            groupIds={['1', '2']}
            onActionTaken={jest.fn()}
            onQueryChange={jest.fn()}
            onSortChange={jest.fn()}
            query=""
            queryCount={10}
            selection={{
              projects: [1],
              environments: ['production'],
              datetime: {start: null, end: null, period: '24h', utc: true},
            }}
            sort={IssueSortOptions.RECOMMENDED}
          />
        </IssueSelectionProvider>
        <SlotOutlets />
        <CommandPaletteTree
          onTree={tree => {
            treeRef.current = tree;
          }}
        />
      </CommandPaletteProvider>,
      {organization}
    );
    renderGlobalModal();

    await waitFor(() => {
      expect(treeRef.current.length).toBeGreaterThan(0);
    });

    const issueFeedNode = treeRef.current.find(
      node => node.display.label === 'Issues Feed'
    );
    const markAllNode = issueFeedNode?.children.find(
      child => child.display.label === 'Mark all issues as'
    );
    const resolvedAction = markAllNode?.children.find(
      child => child.display.label === 'Resolved' && 'onAction' in child
    );

    expect(resolvedAction).toBeDefined();

    act(() => {
      if (resolvedAction && 'onAction' in resolvedAction) {
        resolvedAction.onAction();
      }
    });

    expect(toast.loading).not.toHaveBeenCalled();
    expect(
      await screen.findByText(
        'You are about to resolve all 10 issues matching this search. Are you sure? Issues that resolve on their own, like cron and uptime issues, will be skipped.'
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    expect(toast.loading).toHaveBeenCalledWith('Saving changes…');
    expect(bulkUpdateMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/issues/`,
      expect.objectContaining({
        query: {
          query: '',
          project: [1],
          environment: ['production'],
          statsPeriod: '24h',
          utc: true,
          sort: IssueSortOptions.RECOMMENDED,
        },
      })
    );
  });

  it('only offers teams the org admin is a member of', async () => {
    OrganizationStore.onUpdate(organization, {replace: true});
    TeamStore.loadInitialData(
      [
        TeamFixture({id: '1', slug: 'member-team', isMember: true}),
        TeamFixture({id: '2', slug: 'other-team', isMember: false}),
      ],
      false,
      null
    );
    const treeRef: {current: Array<CollectionTreeNode<CMDKActionData>>} = {current: []};

    render(
      <CommandPaletteProvider>
        <IssueSelectionProvider visibleGroupIds={['1', '2']}>
          <IssueListCommandPaletteActions
            groupIds={['1', '2']}
            onActionTaken={jest.fn()}
            onQueryChange={jest.fn()}
            onSortChange={jest.fn()}
            query=""
            queryCount={10}
            selection={{
              projects: [1],
              environments: [],
              datetime: {start: null, end: null, period: null, utc: true},
            }}
            sort={IssueSortOptions.DATE}
          />
        </IssueSelectionProvider>
        <SlotOutlets />
        <CommandPaletteTree
          onTree={tree => {
            treeRef.current = tree;
          }}
        />
      </CommandPaletteProvider>,
      {organization}
    );

    await waitFor(() => {
      expect(treeRef.current.length).toBeGreaterThan(0);
    });

    const assignedToLabels = treeRef.current
      .find(node => node.display.label === 'Issues Feed')
      ?.children.find(child => child.display.label === 'Mark all issues as')
      ?.children.find(child => child.display.label === 'Assigned to')
      ?.children.map(child => child.display.label);

    expect(assignedToLabels).toContain('#member-team');
    expect(assignedToLabels).not.toContain('#other-team');
  });
});
