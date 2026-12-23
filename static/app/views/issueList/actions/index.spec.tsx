import {Fragment, useLayoutEffect, type ComponentProps} from 'react';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Container} from '@sentry/scraps/layout';
import {GlobalModal} from '@sentry/scraps/modal';

import {
  StreamGroupTable,
  useStreamGroupColumns,
} from 'sentry/components/stream/groupColumns';
import {GroupStore} from 'sentry/stores/groupStore';
import type {Group} from 'sentry/types/group';
import {GroupStatus, IssueCategory, IssueType} from 'sentry/types/group';
import * as analytics from 'sentry/utils/analytics';
import {IssueListActions} from 'sentry/views/issueList/actions';
import {ISSUE_LIST_COLUMNS} from 'sentry/views/issueList/groupListBody';
import {
  IssueSelectionProvider,
  useIssueSelectionActions,
} from 'sentry/views/issueList/issueSelectionContext';
import {DEFAULT_QUERY, IssueSortOptions} from 'sentry/views/issueList/utils';

const organization = OrganizationFixture();

const defaultProps = {
  allResultsVisible: false,
  query: '',
  queryCount: 15,
  sort: IssueSortOptions.DATE,
  projectId: 'project-slug',
  selection: {
    projects: [1],
    environments: [],
    datetime: {start: null, end: null, period: null, utc: true},
  },
  groupIds: ['1', '2', '3'],
  onRealtimeChange: jest.fn(),
  onSelectStatsPeriod: jest.fn(),
  realtimeActive: false,
  statsPeriod: '24h',
  onDelete: jest.fn(),
  displayReprocessingActions: false,
};

const EMPTY_SELECTED_IDS: string[] = [];

function SelectionInitializer({
  allSelected = false,
  selectedIds = EMPTY_SELECTED_IDS,
}: {
  allSelected?: boolean;
  selectedIds?: string[];
}) {
  const {toggleSelect, toggleSelectAllVisible} = useIssueSelectionActions();

  useLayoutEffect(() => {
    selectedIds.forEach(id => toggleSelect(id));
    if (allSelected) {
      toggleSelectAllVisible();
    }
  }, [allSelected, selectedIds, toggleSelect, toggleSelectAllVisible]);

  return null;
}

function IssueListActionsTable(
  props: Omit<ComponentProps<typeof IssueListActions>, 'columns' | 'selectionEnabled'>
) {
  const {columns, selectionEnabled} = useStreamGroupColumns({
    canSelect: true,
    displayReprocessingLayout: props.displayReprocessingActions,
    withChart: true,
    withColumns: ISSUE_LIST_COLUMNS,
  });

  return (
    <StreamGroupTable columns={columns}>
      <IssueListActions
        {...props}
        columns={columns}
        selectionEnabled={selectionEnabled}
      />
    </StreamGroupTable>
  );
}

function WrappedComponent({
  selectedIds,
  allSelected,
  ...props
}: {
  [key: string]: any;
  allSelected?: boolean;
  selectedIds?: string[];
}) {
  const groupIds = props.groupIds ?? defaultProps.groupIds;

  return (
    <Fragment>
      <GlobalModal />
      <Container containerType="inline-size">
        <IssueSelectionProvider visibleGroupIds={groupIds}>
          <SelectionInitializer selectedIds={selectedIds} allSelected={allSelected} />
          <IssueListActionsTable {...defaultProps} {...props} groupIds={groupIds} />
        </IssueSelectionProvider>
      </Container>
    </Fragment>
  );
}

describe('IssueListActions', () => {
  beforeEach(() => {
    GroupStore.reset();
    jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1000);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [ProjectFixture({id: '1'})],
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  describe('selection state', () => {
    it('hides action buttons when nothing is selected', () => {
      render(<WrappedComponent />);

      expect(screen.queryByRole('button', {name: 'Resolve'})).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Archive'})).not.toBeInTheDocument();
    });

    it('shows action buttons when any items are selected', async () => {
      render(<WrappedComponent selectedIds={['1']} />);

      expect(await screen.findByRole('button', {name: 'Resolve'})).toBeEnabled();
      expect(screen.getByRole('button', {name: 'Archive'})).toBeEnabled();
    });

    it('shows select all checkbox as checked when all items are selected', async () => {
      render(<WrappedComponent selectedIds={['1', '2', '3']} />);

      // When all selected, label changes to "Deselect all"
      expect(await screen.findByRole('checkbox', {name: 'Deselect all'})).toBeChecked();
    });

    it('shows select all checkbox as indeterminate when some items are selected', async () => {
      render(<WrappedComponent selectedIds={['1']} />);

      const checkbox = await screen.findByRole('checkbox', {name: 'Select all'});
      expect(checkbox).toBePartiallyChecked();
    });
  });

  describe('Bulk', () => {
    describe('Total results greater than bulk limit', () => {
      it('after checking "Select all" checkbox, displays bulk select message', async () => {
        render(<WrappedComponent queryCount={1500} />);

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        expect(screen.getByText('3 issues on this page selected.')).toBeInTheDocument();
        await userEvent.click(
          screen.getByText('Select the first 1,000 issues that match this search query.')
        );
        expect(
          screen.getByText(
            'Selected up to the first 1,000 issues that match this search query.'
          )
        ).toBeInTheDocument();
      });

      it('bulk resolves with the current search filters and sort', async () => {
        const apiMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
        });

        render(
          <WrappedComponent
            queryCount={1500}
            sort={IssueSortOptions.FREQ}
            selection={{
              projects: [1],
              environments: ['production'],
              datetime: {start: null, end: null, period: '24h', utc: true},
            }}
          />
        );
        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        await userEvent.click(
          screen.getByText(/Select the first 1,000 issues that match this search query/)
        );

        await userEvent.click(await screen.findByRole('button', {name: 'Resolve'}));

        await screen.findByRole('dialog');

        await userEvent.click(screen.getByRole('button', {name: 'Bulk resolve issues'}));

        expect(apiMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: {
              project: [1],
              query: '',
              environment: ['production'],
              statsPeriod: '24h',
              utc: true,
              sort: IssueSortOptions.FREQ,
            },
            data: {status: 'resolved', statusDetails: {}, substatus: null},
          })
        );
      });

      it('bulk sets priority', async () => {
        const apiMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
        });

        render(<WrappedComponent queryCount={1500} />);

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));
        await userEvent.click(
          screen.getByText(/Select the first 1,000 issues that match this search query/)
        );
        await userEvent.click(await screen.findByRole('button', {name: 'Set Priority'}));
        await userEvent.click(screen.getByRole('menuitemradio', {name: 'High'}));

        expect(
          within(screen.getByRole('dialog')).getByText(
            'Are you sure you want to reprioritize to high the first 1,000 issues that match the search?'
          )
        ).toBeInTheDocument();

        await userEvent.click(
          screen.getByRole('button', {name: 'Bulk reprioritize issues'})
        );

        expect(apiMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: {
              project: [1],
              query: '',
              environment: [],
              utc: true,
              sort: IssueSortOptions.DATE,
            },
            data: {priority: 'high'},
          })
        );
      });
    });

    describe('Total results less than bulk limit', () => {
      it('after checking "Select all" checkbox, displays bulk select message', async () => {
        render(<WrappedComponent queryCount={15} />);

        const checkbox = screen.getByRole('checkbox', {name: 'Select all'});
        await userEvent.click(checkbox);
        expect(checkbox).toBeChecked();
        await userEvent.click(
          screen.getByText(/Select all 15 issues that match this search query/)
        );
        expect(
          screen.getByText('Selected all 15 issues that match this search query.')
        ).toBeInTheDocument();
      });

      it('bulk resolves', async () => {
        const apiMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
        });

        render(<WrappedComponent queryCount={15} />);

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        await userEvent.click(
          screen.getByText(/Select all 15 issues that match this search query/)
        );

        await userEvent.click(await screen.findByRole('button', {name: 'Resolve'}));

        const modal = screen.getByRole('dialog');

        await userEvent.click(
          within(modal).getByRole('button', {name: 'Bulk resolve issues'})
        );

        expect(apiMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: {
              project: [1],
              query: '',
              environment: [],
              utc: true,
              sort: IssueSortOptions.DATE,
            },
            data: {status: 'resolved', statusDetails: {}, substatus: null},
          })
        );
      });
    });

    describe('Selected on page', () => {
      it('resolves selected items', async () => {
        const apiMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
        });

        render(
          <WrappedComponent groupIds={['1', '2', '3', '6', '9']} selectedIds={['1']} />
        );

        const resolveButton = screen.getByRole('button', {name: 'Resolve'});
        expect(resolveButton).toBeEnabled();
        await userEvent.click(resolveButton);

        expect(apiMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: {id: ['1'], project: [1]},
            data: {status: 'resolved', statusDetails: {}, substatus: null},
          })
        );
      });

      it('shows the validation message returned by the API when the update fails', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
          statusCode: 400,
          body: {
            statusDetails: {
              inNextRelease: [
                "No release data present in the system to form a basis for 'Next Release'",
              ],
            },
          },
        });

        render(
          <WrappedComponent groupIds={['1', '2', '3', '6', '9']} selectedIds={['1']} />
        );

        await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

        expect(
          await screen.findByText(
            "Unable to update issues: No release data present in the system to form a basis for 'Next Release'"
          )
        ).toBeInTheDocument();
      });

      it('shows a generic message when the failed update has no error details', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
          statusCode: 500,
          body: {},
        });

        render(
          <WrappedComponent groupIds={['1', '2', '3', '6', '9']} selectedIds={['1']} />
        );

        await userEvent.click(screen.getByRole('button', {name: 'Resolve'}));

        expect(await screen.findByText('Unable to update issues')).toBeInTheDocument();
      });
    });
  });

  it('can set priority', async () => {
    const apiMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      method: 'PUT',
    });
    render(<WrappedComponent {...defaultProps} selectedIds={['1']} />);

    await userEvent.click(screen.getByRole('button', {name: 'Set Priority'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'High'}));

    expect(apiMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: {id: ['1'], project: [1]},
        data: {priority: 'high'},
      })
    );
  });

  it('can archive an issue until escalating', async () => {
    const analyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    const apiMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      method: 'PUT',
    });
    render(<WrappedComponent {...defaultProps} selectedIds={['1']} />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Archive'}));

    expect(apiMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: {id: ['1'], project: [1]},
        data: {
          status: 'ignored',
          statusDetails: {},
          substatus: 'archived_until_escalating',
        },
      })
    );

    expect(analyticsSpy).toHaveBeenCalledWith(
      'issues_stream.archived',
      expect.objectContaining({action_substatus: 'archived_until_escalating'})
    );
  });

  it('can unarchive an issue when the query contains is:archived', async () => {
    const apiMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      method: 'PUT',
    });
    render(
      <WrappedComponent {...defaultProps} query="is:archived" selectedIds={['1']} />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Unarchive'}));

    expect(apiMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({id: ['1'], project: [1]}),
        data: {status: 'unresolved', statusDetails: {}},
      })
    );
  });

  describe('merge by ID', () => {
    const source = GroupFixture({id: '1', shortId: 'WEB-1'});
    const other = GroupFixture({id: '42', shortId: 'WEB-2', title: 'Connection lost'});

    beforeEach(() => {
      GroupStore.loadInitialData([source, GroupFixture({id: '2'})]);
    });

    it('keeps merging disabled for an unsupported selection', async () => {
      GroupStore.loadInitialData([
        GroupFixture({issueCategory: IssueCategory.PERFORMANCE}),
      ]);
      render(<WrappedComponent selectedIds={['1']} />);

      expect(await screen.findByRole('button', {name: 'Merge with...'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it.each([
      'WEB-2',
      'https://org-slug.sentry.io/issues/WEB-2/?environment=production',
      '/issues/WEB-2/',
    ])('previews and merges an issue outside the results from %s', async input => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/shortids/WEB-2/',
        body: {group: other},
      });
      const merge = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'PUT',
        body: {merge: {parent: other.id, children: [source.id]}},
      });
      render(<WrappedComponent selectedIds={['1']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Merge with...'}));
      const dialog = within(screen.getByRole('dialog'));
      const button = dialog.getByRole('button', {name: 'Merge'});
      expect(button).toHaveAttribute('aria-disabled', 'true');
      expect(dialog.getByText('WEB-1')).toBeInTheDocument();
      await userEvent.click(dialog.getByRole('textbox', {name: 'Merge with'}));
      await userEvent.paste(input);
      expect(await dialog.findByText('Connection lost')).toBeInTheDocument();
      expect(merge).not.toHaveBeenCalled();
      await userEvent.click(button);

      expect(merge).toHaveBeenCalledWith(
        '/organizations/org-slug/issues/',
        expect.objectContaining({
          query: {id: ['1', '42'], project: [1]},
          data: {merge: 1},
        })
      );
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      expect(GroupStore.get('1')).toBeUndefined();
    });

    it.each([
      'https://org-slug.sentry.io/issues/?project=1',
      'https://org-slug.sentry.io/issues/search/',
    ])('rejects a URL without a valid issue ID (%s)', async url => {
      render(<WrappedComponent selectedIds={['1']} />);
      await userEvent.click(screen.getByRole('button', {name: 'Merge with...'}));
      const dialog = within(screen.getByRole('dialog'));
      await userEvent.click(dialog.getByRole('textbox'));
      await userEvent.paste(url);

      expect(
        await dialog.findByText('Enter a valid issue ID or URL.')
      ).toBeInTheDocument();
      expect(dialog.getByRole('button', {name: 'Merge'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it.each([
      ['Choose a different issue.', source],
      [
        'Only issues in the same project can be merged.',
        {...other, project: ProjectFixture({id: '99'})},
      ],
      [
        'Only error issues can be merged.',
        {...other, issueCategory: IssueCategory.PERFORMANCE},
      ],
    ] as const)('rejects an incompatible issue (%s)', async (message, group) => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/shortids/42/',
        body: {group},
      });
      render(<WrappedComponent selectedIds={['1']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Merge with...'}));
      const dialog = within(screen.getByRole('dialog'));
      await userEvent.click(dialog.getByRole('textbox'));
      await userEvent.paste('42');
      expect(await dialog.findByText(message)).toBeInTheDocument();
      expect(dialog.getByRole('button', {name: 'Merge'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it.each(['An issue in this request has an unfinished merge or unmerge.', undefined])(
      'shows the merge conflict message or a fallback for detail %s',
      async detail => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
          statusCode: 409,
          body: {detail},
        });
        render(<WrappedComponent selectedIds={['1', '2']} />);

        await userEvent.click(screen.getByRole('button', {name: 'Merge Selected'}));
        await userEvent.click(
          screen.getByRole('button', {name: 'Merge 2 selected issues'})
        );

        expect(
          await screen.findByText(detail ?? 'Unable to merge events. Please try again.')
        ).toBeInTheDocument();
      }
    );

    it('keeps the confirmation and request for multiple selected issues', async () => {
      const merge = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'PUT',
        body: {merge: {parent: '1', children: ['2']}},
      });
      render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Merge Selected'}));
      expect(merge).not.toHaveBeenCalled();
      await userEvent.click(
        screen.getByRole('button', {name: 'Merge 2 selected issues'})
      );
      expect(merge).toHaveBeenCalledWith(
        '/organizations/org-slug/issues/',
        expect.objectContaining({query: {id: ['1', '2'], project: [1]}, data: {merge: 1}})
      );
    });
  });

  it('can resolve but not merge issues from different projects', async () => {
    jest.spyOn(GroupStore, 'get').mockImplementation(id => {
      switch (id) {
        case '1':
          return GroupFixture({project: ProjectFixture({slug: 'project-1'})});
        default:
          return GroupFixture({project: ProjectFixture({slug: 'project-2'})});
      }
    });

    render(<WrappedComponent selectedIds={['1', '2', '3']} />);

    // Can resolve but not merge issues from multiple projects
    expect(await screen.findByRole('button', {name: 'Resolve'})).toBeEnabled();
    expect(screen.getByRole('button', {name: 'Merge Selected'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it.each([
    ['cron', IssueType.MONITOR_CHECK_IN_FAILURE],
    ['uptime', IssueType.UPTIME_DOMAIN_FAILURE],
  ])('disables resolve when the selection includes a %s issue', async (_, issueType) => {
    GroupStore.add([
      GroupFixture({id: '1'}),
      GroupFixture({id: '2', issueCategory: IssueCategory.OUTAGE, issueType}),
    ]);
    const updateMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      method: 'PUT',
    });

    render(<WrappedComponent selectedIds={['1', '2']} />);

    const resolveButton = await screen.findByRole('button', {name: 'Resolve'});
    expect(resolveButton).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('button', {name: 'More resolve options'})).toBeDisabled();
    expect(screen.getByRole('button', {name: 'Archive'})).toBeEnabled();

    act(() => resolveButton.focus());
    expect(resolveButton).toHaveFocus();
    expect(
      await screen.findByText(/Your selection includes issues that resolve on their own/)
    ).toBeInTheDocument();

    await userEvent.click(resolveButton);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(updateMock).not.toHaveBeenCalled();
  });

  it.each([
    ['hides', 'resolved', GroupStatus.RESOLVED, false],
    ['shows', 'archived', GroupStatus.IGNORED, true],
  ])(
    '%s the unresolve option when the selection includes a %s cron issue',
    async (_, _label, status, isShown) => {
      GroupStore.add([
        GroupFixture({
          id: '1',
          issueCategory: IssueCategory.OUTAGE,
          issueType: IssueType.MONITOR_CHECK_IN_FAILURE,
          status,
        } as Partial<Group>),
      ]);

      render(<WrappedComponent selectedIds={['1']} />);

      await userEvent.click(
        await screen.findByRole('button', {name: 'More issue actions'})
      );
      expect(
        await screen.findByRole('menuitemradio', {name: 'Delete'})
      ).toBeInTheDocument();
      expect(
        screen.queryAllByRole('menuitemradio', {name: 'Set status to: Unresolved'})
      ).toHaveLength(isShown ? 1 : 0);
    }
  );

  it('disables archive when the selection includes a resolved cron issue', async () => {
    GroupStore.add([
      GroupFixture({id: '1'}),
      GroupFixture({
        id: '2',
        issueCategory: IssueCategory.OUTAGE,
        issueType: IssueType.MONITOR_CHECK_IN_FAILURE,
        status: GroupStatus.RESOLVED,
        statusDetails: {},
      }),
    ]);

    render(<WrappedComponent selectedIds={['1', '2']} />);

    const archiveButton = await screen.findByRole('button', {name: 'Archive'});
    expect(archiveButton).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('button', {name: 'Archive options'})).toBeDisabled();

    act(() => archiveButton.focus());
    expect(
      await screen.findByText(/Your selection includes resolved issues/)
    ).toBeInTheDocument();
  });

  it.each([
    ['Resolve', 'Bulk resolve issues', 'resolved', /Issues that resolve on their own/],
    [
      'Archive',
      'Bulk archive issues',
      'ignored',
      /Resolved issues that reopen on their own/,
    ],
  ])(
    'enables %s for all matching issues when some are not eligible',
    async (action, confirmLabel, status, skipMessage) => {
      GroupStore.add([
        GroupFixture({id: '1'}),
        GroupFixture({
          id: '2',
          issueCategory: IssueCategory.OUTAGE,
          issueType: IssueType.MONITOR_CHECK_IN_FAILURE,
          status: GroupStatus.RESOLVED,
          statusDetails: {},
        }),
      ]);
      const updateMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        method: 'PUT',
      });

      render(<WrappedComponent groupIds={['1', '2']} queryCount={100} />);
      await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));
      expect(await screen.findByRole('button', {name: action})).toHaveAttribute(
        'aria-disabled',
        'true'
      );

      await userEvent.click(screen.getByText(/Select all 100 issues/));
      await userEvent.click(screen.getByRole('button', {name: action}));
      const modal = await screen.findByRole('dialog');
      expect(within(modal).getByText(skipMessage)).toBeInTheDocument();
      await userEvent.click(within(modal).getByRole('button', {name: confirmLabel}));

      expect(updateMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: expect.objectContaining({status})})
      );
    }
  );

  it('sets the project ID when My Projects is selected', async () => {
    jest
      .spyOn(GroupStore, 'get')
      .mockImplementation(id =>
        GroupFixture({id, project: ProjectFixture({id: '123', slug: 'project-1'})})
      );

    const apiMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      method: 'PUT',
    });

    render(
      <WrappedComponent
        selectedIds={['1']}
        selection={{
          // No selected projects => My Projects
          projects: [],
          environments: [],
          datetime: {start: null, end: null, period: null, utc: true},
        }}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Resolve'}));

    // API request should have project ID set to 123
    await waitFor(() => {
      expect(apiMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({query: {id: ['1'], project: ['123']}})
      );
    });
  });

  describe('copy', () => {
    beforeEach(() => {
      localStorage.clear();
      jest.spyOn(analytics, 'trackAnalytics');
      Object.assign(navigator, {clipboard: {writeText: jest.fn().mockResolvedValue('')}});
      GroupStore.loadInitialData([
        GroupFixture({
          id: '1',
          shortId: 'PROJ-1',
          permalink: 'https://sentry.io/organizations/org-slug/issues/1/',
        }),
        GroupFixture({
          id: '2',
          shortId: 'PROJ-2',
          permalink: 'https://sentry.io/organizations/org-slug/issues/2/',
        }),
        GroupFixture({id: '3', shortId: 'PROJ-3'}),
      ]);
    });

    it('copies selected issue IDs from the top level button by default', async () => {
      render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Copy Short-IDs'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith('PROJ-1\nPROJ-2');
      expect(analytics.trackAnalytics).toHaveBeenCalledWith(
        'issues_stream.copied',
        expect.objectContaining({copy_type: 'short_ids', count: 2})
      );
    });

    it('copies selected issue links from the dropdown', async () => {
      render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Copy options'}));
      await userEvent.click(
        screen.getByRole('menuitemradio', {name: 'Copy Issue Links'})
      );

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        'https://sentry.io/organizations/org-slug/issues/1/\nhttps://sentry.io/organizations/org-slug/issues/2/'
      );
      expect(analytics.trackAnalytics).toHaveBeenCalledWith(
        'issues_stream.copied',
        expect.objectContaining({copy_type: 'links', count: 2})
      );
    });

    it('remembers the last copy option as the top level action', async () => {
      const {unmount} = render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Copy options'}));
      await userEvent.click(
        screen.getByRole('menuitemradio', {name: 'Copy Issue Links'})
      );
      expect(screen.getByRole('button', {name: 'Copy Links'})).toBeInTheDocument();

      unmount();
      render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'Copy Links'}));
      expect(navigator.clipboard.writeText).toHaveBeenLastCalledWith(
        'https://sentry.io/organizations/org-slug/issues/1/\nhttps://sentry.io/organizations/org-slug/issues/2/'
      );
    });

    it('disables copy when all issues in the query are selected', async () => {
      render(<WrappedComponent queryCount={1500} />);

      await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));
      await userEvent.click(
        screen.getByText(/Select the first 1,000 issues that match this search query/)
      );

      expect(screen.getByRole('button', {name: 'Copy Short-IDs'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(screen.getByRole('button', {name: 'Copy options'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('performance issues', () => {
    it('disables options that are not supported for performance issues', async () => {
      jest.spyOn(GroupStore, 'get').mockImplementation(id => {
        switch (id) {
          case '1':
            return GroupFixture({issueCategory: IssueCategory.ERROR});
          default:
            return GroupFixture({issueCategory: IssueCategory.PERFORMANCE});
        }
      });

      render(<WrappedComponent selectedIds={['1', '2']} />);

      // Resolve and ignore are supported
      expect(screen.getByRole('button', {name: 'Resolve'})).toBeEnabled();
      expect(screen.getByRole('button', {name: 'Archive'})).toBeEnabled();

      // Merge is not supported and should be disabled
      expect(screen.getByRole('button', {name: 'Merge Selected'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );

      // Open overflow menu
      await userEvent.click(screen.getByRole('button', {name: 'More issue actions'}));

      // 'Add to Bookmarks' is supported
      expect(
        screen.getByRole('menuitemradio', {name: 'Add to Bookmarks'})
      ).not.toHaveAttribute('aria-disabled');
    });

    it('disables delete if user does not have permission to delete issues', async () => {
      jest.spyOn(GroupStore, 'get').mockImplementation(id => {
        return GroupFixture({id});
      });

      render(<WrappedComponent selectedIds={['1', '2']} />);

      await userEvent.click(screen.getByRole('button', {name: 'More issue actions'}));
      expect(screen.getByRole('menuitemradio', {name: 'Delete'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(screen.getByRole('menuitemradio', {name: 'Delete'})).toHaveTextContent(
        'You do not have permission to delete issues'
      );
    });

    describe('bulk action performance issues', () => {
      const orgWithPerformanceIssues = OrganizationFixture({access: ['event:admin']});

      beforeEach(() => {
        GroupStore.loadInitialData([
          GroupFixture({
            id: '1',
            issueCategory: IssueCategory.DB_QUERY,
            issueType: IssueType.PERFORMANCE_SLOW_DB_QUERY,
          }),
          GroupFixture({
            id: '2',
            issueCategory: IssueCategory.METRIC,
            issueType: IssueType.METRIC_ISSUE,
          }),
          GroupFixture({id: '3'}),
        ]);
      });

      it('disables Delete for an explicit selection containing a metric issue', async () => {
        render(<WrappedComponent selectedIds={['1', '2']} />, {
          organization: orgWithPerformanceIssues,
        });

        await userEvent.click(screen.getByRole('button', {name: 'More issue actions'}));
        expect(screen.getByRole('menuitemradio', {name: 'Delete'})).toHaveAttribute(
          'aria-disabled',
          'true'
        );
      });

      it('keeps Delete disabled when all visible matches are unsupported', async () => {
        render(<WrappedComponent groupIds={['2']} queryCount={100} />, {
          organization: orgWithPerformanceIssues,
        });

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));
        await userEvent.click(
          screen.getByText(/Select all 100 issues that match this search query/)
        );
        await userEvent.click(screen.getByRole('button', {name: 'More issue actions'}));
        expect(screen.getByRole('menuitemradio', {name: 'Delete'})).toHaveAttribute(
          'aria-disabled',
          'true'
        );
      });

      it.each([
        [DEFAULT_QUERY, 'error,db_query,http_client,frontend,mobile,preprod,ai_detected'],
        [
          'issue.category:feedback',
          'error,db_query,http_client,frontend,mobile,feedback,preprod,ai_detected',
        ],
        [
          'issue.type:feedback',
          'error,db_query,http_client,frontend,mobile,feedback,preprod,ai_detected',
        ],
      ])('filters bulk delete for %s', async (query, categories) => {
        const bulkDeleteMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'DELETE',
        });

        render(
          <WrappedComponent
            query={query}
            queryCount={100}
            sort={IssueSortOptions.FREQ}
          />,
          {organization: orgWithPerformanceIssues}
        );

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        await userEvent.click(
          screen.getByText(/Select all 100 issues that match this search query/)
        );

        await userEvent.click(
          await screen.findByRole('button', {name: 'More issue actions'})
        );
        await userEvent.click(screen.getByRole('menuitemradio', {name: 'Delete'}));

        const modal = screen.getByRole('dialog');

        expect(
          within(modal).getByText(
            /monitor, regression, and configuration issues will be skipped/i
          )
        ).toBeInTheDocument();

        await userEvent.click(
          within(modal).getByRole('button', {name: 'Bulk delete issues'})
        );

        expect(bulkDeleteMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({
              query: `${query} issue.category:[${categories}]`,
              sort: IssueSortOptions.FREQ,
            }),
          })
        );
      });

      it('silently filters out performance issues when bulk merging', async () => {
        const bulkMergeMock = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/issues/',
          method: 'PUT',
        });

        // Ensure that all issues have the same project so we can merge
        jest
          .spyOn(GroupStore, 'get')
          .mockReturnValue(GroupFixture({project: ProjectFixture({slug: 'project-1'})}));

        render(
          <WrappedComponent
            query={DEFAULT_QUERY}
            queryCount={100}
            sort={IssueSortOptions.FREQ}
          />,
          {organization: orgWithPerformanceIssues}
        );

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        await userEvent.click(
          screen.getByText(/Select all 100 issues that match this search query/)
        );

        await userEvent.click(screen.getByRole('button', {name: 'Merge Selected'}));

        const modal = screen.getByRole('dialog');

        expect(
          within(modal).getByText(/merging performance issues is not yet supported/i)
        ).toBeInTheDocument();

        await userEvent.click(
          within(modal).getByRole('button', {name: 'Bulk merge issues'})
        );

        expect(bulkMergeMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({
              query: DEFAULT_QUERY + ' issue.category:error',
              sort: IssueSortOptions.FREQ,
            }),
          })
        );
      });

      it('shows merge button when multiple issues are selected', async () => {
        // Ensure that all issues have the same project so we can merge
        jest
          .spyOn(GroupStore, 'get')
          .mockReturnValue(GroupFixture({project: ProjectFixture({slug: 'project-1'})}));

        render(<WrappedComponent queryCount={100} />);

        await userEvent.click(screen.getByRole('checkbox', {name: 'Select all'}));

        await userEvent.click(
          screen.getByText(/Select all 100 issues that match this search query/)
        );

        // Should show merge button directly when multiple issues are selected
        expect(screen.getByRole('button', {name: 'Merge Selected'})).toBeInTheDocument();
      });
    });
  });
});
