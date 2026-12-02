import {
  ActionFilterFixture,
  ActionFixture,
  AutomationFixture,
} from 'sentry-fixture/automations';
import {
  AllProjectsDetectorFixture,
  MetricDetectorFixture,
} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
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

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {
  LLM_CONTEXT_MAX_ROWS,
  useLLMContext,
} from 'sentry/views/seerExplorer/contexts/llmContext';

import AutomationsList from './list';

// Cells the container is too narrow to show are hidden rather than dropped, so
// the row still holds every column in order: name, last triggered, action,
// projects, connected monitors.
const projectsCell = (row: HTMLElement) =>
  within(row).getAllByRole('cell', {hidden: true})[3]!;

describe('AutomationsList', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({id: '1', slug: 'project-1'});
  const detector = MetricDetectorFixture({
    id: '1',
    name: 'Detector 1',
    projectId: project.id,
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/users/1/',
      body: UserFixture(),
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      body: {},
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({name: 'Automation 1'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/1/',
      body: detector,
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [detector],
      match: [MockApiClient.matchQuery({id: ['1']})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [project],
    });
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    ProjectsStore.loadInitialData([project]);
  });

  it('displays all automation info correctly', async () => {
    render(<AutomationsList />, {organization});
    await screen.findByText('Automation 1');

    const row = screen.getByTestId('automation-list-row');

    // Name
    expect(within(row).getByText('Automation 1')).toBeInTheDocument();
    // Action
    expect(within(row).getByText('Slack')).toBeInTheDocument();
    // Monitors
    expect(within(row).getByText('1 monitor')).toBeInTheDocument();
  });

  it('displays connected detectors and projects via a single batch request', async () => {
    const project2 = ProjectFixture({id: '2', slug: 'project-2'});
    const detector2 = MetricDetectorFixture({
      id: '2',
      name: 'Detector 2',
      projectId: project2.id,
    });
    ProjectsStore.loadInitialData([project, project2]);

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [
        AutomationFixture({id: '100', name: 'Automation 1', detectorIds: ['1']}),
        AutomationFixture({id: '101', name: 'Automation 2', detectorIds: ['2']}),
      ],
    });

    const batchDetectorsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [detector, detector2],
      match: [MockApiClient.matchQuery({id: ['1', '2']})],
    });

    render(<AutomationsList />, {organization});
    const rows = await screen.findAllByTestId('automation-list-row');
    expect(rows).toHaveLength(2);

    // Both rows should be served by a single batch request for detectors
    await waitFor(() => {
      expect(batchDetectorsRequest).toHaveBeenCalledTimes(1);
    });

    // Projects column should show the correct project for each row
    await waitFor(() => {
      expect(
        within(rows[0]!).getByRole('link', {name: 'View Project Details', hidden: true})
      ).toHaveAttribute('aria-description', 'project-1');
      expect(
        within(rows[1]!).getByRole('link', {name: 'View Project Details', hidden: true})
      ).toHaveAttribute('aria-description', 'project-2');
    });

    // Hovercard should display the detector name
    await userEvent.hover(within(rows[0]!).getByText('1 monitor'));
    expect(await screen.findByRole('link', {name: /Detector 1/})).toBeInTheDocument();
  });

  it('shows empty projects cell when automation has no detectors', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({id: '100', name: 'No Detectors', detectorIds: []})],
    });

    render(<AutomationsList />, {organization});
    const row = await screen.findByTestId('automation-list-row');

    // Projects column should show em dash for automation with no detectors
    expect(within(projectsCell(row)).getByText('—')).toBeInTheDocument();
  });

  it('shows all projects for an all-projects detector', async () => {
    const allProjectsDetector = AllProjectsDetectorFixture({id: '10'});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({id: '100', detectorIds: [allProjectsDetector.id]})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [allProjectsDetector],
      match: [MockApiClient.matchQuery({id: [allProjectsDetector.id]})],
    });

    render(<AutomationsList />, {organization});

    const row = await screen.findByTestId('automation-list-row');
    expect(
      await within(projectsCell(row)).findByText('All Projects')
    ).toBeInTheDocument();
  });

  it('can filter by project', async () => {
    const mockAutomationsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({name: 'Automation 1'})],
    });

    render(<AutomationsList />, {organization});

    await screen.findByText('Automation 1');

    expect(mockAutomationsRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.objectContaining({project: [1]})})
    );
  });

  it('can sort the table', async () => {
    const mockAutomationsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({name: 'Automation 1'})],
    });
    const {router} = render(<AutomationsList />, {organization});
    await screen.findByText('Automation 1');

    // Default sort is connectedWorkflows descending
    expect(mockAutomationsRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({sortBy: '-lastTriggered'}),
      })
    );

    // Click on Name column header to sort
    await userEvent.click(
      within(
        screen.getByRole('columnheader', {name: 'Select all on page Name'})
      ).getByRole('button')
    );

    await waitFor(() => {
      expect(mockAutomationsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({sortBy: 'name'})})
      );
    });
    expect(router.location.query.sort).toBe('name');

    // Click on Name column header again to change sort direction
    await userEvent.click(
      within(
        screen.getByRole('columnheader', {name: 'Select all on page Name'})
      ).getByRole('button')
    );

    await waitFor(() => {
      expect(mockAutomationsRequest).toHaveBeenLastCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({sortBy: '-name'})})
      );
    });
    expect(router.location.query.sort).toBe('-name');
  });

  it('clears the cursor in a new history entry when sorting', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({name: 'Automation 1'})],
    });
    const {router} = render(<AutomationsList />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/automations/', query: {cursor: '0:25:0'}},
      },
    });
    await screen.findByText('Automation 1');

    await userEvent.click(
      within(
        screen.getByRole('columnheader', {name: 'Select all on page Name'})
      ).getByRole('button')
    );
    await waitFor(() => expect(router.location.query.sort).toBe('name'));
    const sortedQuery = router.location.query;
    act(() => router.navigate(-1));

    expect(sortedQuery.cursor).toBeUndefined();
    await waitFor(() => expect(router.location.query.cursor).toBe('0:25:0'));
    expect(router.location.query.sort).toBeUndefined();
  });

  describe('search', () => {
    it('can filter by action', async () => {
      const mockAutomationActionSlack = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [AutomationFixture({name: 'Slack Automation'})],
        match: [MockApiClient.matchQuery({query: 'action:slack'})],
      });

      render(<AutomationsList />, {organization});
      await screen.findByText('Automation 1');

      // Click through menus to select action:slack
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(await screen.findByRole('option', {name: 'action'}));
      await userEvent.click(await screen.findByRole('option', {name: 'slack'}));

      await screen.findByText('Slack Automation');
      expect(mockAutomationActionSlack).toHaveBeenCalled();
    });

    it('can filter by created_by', async () => {
      const mockAutomationCreatedBy = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [AutomationFixture({name: 'My Automation'})],
        match: [MockApiClient.matchQuery({query: 'created_by:me'})],
      });

      render(<AutomationsList />, {organization});
      await screen.findByText('Automation 1');

      // Click through menus to select created_by:me
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(await screen.findByRole('option', {name: 'created_by'}));
      await userEvent.click(await screen.findByRole('option', {name: 'me'}));

      await screen.findByText('My Automation');
      expect(mockAutomationCreatedBy).toHaveBeenCalled();
    });

    it('pushes the query without the cursor when searching', async () => {
      const {router} = render(<AutomationsList />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/automations/', query: {cursor: '0:25:0', sort: 'name'}},
        },
      });
      await screen.findByText('Automation 1');

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'created_by:me{enter}'
      );
      await waitFor(() =>
        expect(router.location.query).toEqual({query: 'created_by:me', sort: 'name'})
      );
      expect(router.historyAction).toBe('PUSH');
    });
  });

  describe('bulk actions', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/users/1/',
        body: UserFixture(),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {},
      });
      // Set up multiple automations with different states
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [
          AutomationFixture({
            id: '1',
            name: 'Enabled Automation',
            detectorIds: ['1'],
            enabled: true,
          }),
          AutomationFixture({
            id: '2',
            name: 'Disabled Automation',
            detectorIds: [],
            enabled: false,
          }),
          AutomationFixture({
            id: '3',
            name: 'Another Enabled',
            detectorIds: [],
            enabled: true,
          }),
        ],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [detector],
      });
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    });

    it('tells Seer which alerts are selected', async () => {
      let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
      function Component() {
        ({getLLMContext} = useLLMContext());
        return <AutomationsList />;
      }
      const readSelection = () =>
        getLLMContext!()
          .nodes.find(node => node.nodeType === 'alert-list')
          ?.children.find(node => node.nodeType === 'selection')?.data;

      render(<Component />, {organization});
      await screen.findByText('Enabled Automation');
      expect(readSelection()).toBeUndefined();

      const rows = screen.getAllByTestId('automation-list-row');
      await userEvent.click(within(rows[0]!).getByRole('checkbox'));

      await waitFor(() =>
        expect(readSelection()).toEqual(
          expect.objectContaining({
            itemType: 'alert',
            selectedCount: 1,
            allSelected: false,
            selectedItems: [{id: '1', name: 'Enabled Automation', enabled: true}],
          })
        )
      );
    });

    it('can select automations', async () => {
      render(<AutomationsList />, {organization});
      await screen.findByText('Enabled Automation');

      const rows = screen.getAllByTestId('automation-list-row');
      expect(rows).toHaveLength(3);

      // Initially no checkboxes should be checked
      let checkboxes = screen.getAllByRole('checkbox');
      checkboxes.forEach(checkbox => {
        expect(checkbox).not.toBeChecked();
      });

      // Select first automation
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);
      expect(firstRowCheckbox).toBeChecked();

      // Master checkbox should be in indeterminate state
      const masterCheckbox = screen.getAllByRole('checkbox')[0] as HTMLInputElement; // First checkbox is the master
      expect(masterCheckbox.indeterminate).toBe(true);

      // Should not show Enable button since we have no disabled automations selected
      expect(screen.queryByRole('button', {name: 'Enable'})).not.toBeInTheDocument();
      // Should show Disable button since we have enabled automations selected
      expect(screen.getByRole('button', {name: 'Disable'})).toBeInTheDocument();
      // Should always show Delete button
      expect(screen.getByRole('button', {name: 'Delete'})).toBeInTheDocument();

      // Select master checkbox to select all on page
      await userEvent.click(masterCheckbox);
      expect(masterCheckbox).toBeChecked();

      // All checkboxes should be checked
      checkboxes = screen.getAllByRole('checkbox');
      checkboxes.forEach(checkbox => {
        expect(checkbox).toBeChecked();
      });

      // Should show Enable button since we have disabled automations
      expect(screen.getByRole('button', {name: 'Enable'})).toBeInTheDocument();
      // Should show Disable button since we have enabled automations
      expect(screen.getByRole('button', {name: 'Disable'})).toBeInTheDocument();
      // Should always show Delete button
      expect(screen.getByRole('button', {name: 'Delete'})).toBeInTheDocument();
    });

    it('can enable selected automations with confirmation', async () => {
      const updateRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        method: 'PUT',
        body: {},
      });

      render(<AutomationsList />, {organization});
      renderGlobalModal();

      await screen.findByText('Disabled Automation');

      const rows = screen.getAllByTestId('automation-list-row');
      const disabledRow = rows.find(row =>
        within(row).queryByText('Disabled Automation')
      );
      const disabledCheckbox = within(disabledRow!).getByRole('checkbox');
      await userEvent.click(disabledCheckbox);

      // Click Enable button
      await userEvent.click(screen.getByRole('button', {name: 'Enable'}));

      // Should show confirmation modal
      const confirmModal = screen.getByRole('dialog');
      expect(
        screen.getByText(/Are you sure you want to enable this/)
      ).toBeInTheDocument();

      // Confirm the action
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Enable'}));

      await waitFor(() => {
        expect(updateRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/workflows/',
          expect.objectContaining({
            data: {enabled: true},
            query: {id: ['2'], query: undefined, project: undefined, type: 'alert'},
          })
        );
      });
    });

    it('can disable selected automations with confirmation', async () => {
      const updateRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        method: 'PUT',
        body: {},
      });

      render(<AutomationsList />, {organization});
      renderGlobalModal();
      await screen.findByText('Enabled Automation');

      const rows = screen.getAllByTestId('automation-list-row');
      const enabledRow = rows.find(row => within(row).queryByText('Enabled Automation'));
      const enabledCheckbox = within(enabledRow!).getByRole('checkbox');
      await userEvent.click(enabledCheckbox);

      // Click Disable button
      await userEvent.click(screen.getByRole('button', {name: 'Disable'}));

      // Should show confirmation modal
      const confirmModal = screen.getByRole('dialog');
      expect(
        screen.getByText(/Are you sure you want to disable this/)
      ).toBeInTheDocument();

      // Confirm the action
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Disable'}));

      await waitFor(() => {
        expect(updateRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/workflows/',
          expect.objectContaining({
            data: {enabled: false},
            query: {id: ['1'], query: undefined, project: undefined, type: 'alert'},
          })
        );
      });
    });

    it('can delete selected automations with confirmation', async () => {
      const deleteRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        method: 'DELETE',
        body: {},
      });

      render(<AutomationsList />, {organization});
      renderGlobalModal();
      await screen.findByText('Enabled Automation');

      const rows = screen.getAllByTestId('automation-list-row');
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);

      // Click Delete button
      await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

      // Should show confirmation modal
      const confirmModal = screen.getByRole('dialog');
      expect(
        screen.getByText(/Are you sure you want to delete this/)
      ).toBeInTheDocument();

      // Confirm the action
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Delete'}));

      await waitFor(() => {
        expect(deleteRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/workflows/',
          expect.objectContaining({
            query: {id: ['1'], query: undefined, project: undefined, type: 'alert'},
          })
        );
      });
    });

    it('shows option to select all query results when page is selected', async () => {
      const deleteRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        method: 'DELETE',
        body: {},
      });

      render(
        // MonitorViewContainer provides PageFiltersContainer typically
        <PageFiltersContainer>
          <AutomationsList />
        </PageFiltersContainer>,
        {organization}
      );
      renderGlobalModal();

      // Mock the filtered search results - this will be used when search is applied
      const filteredAutomations = Array.from({length: 20}, (_, i) =>
        AutomationFixture({
          id: `filtered-${i}`,
          name: `Slack Automation ${i + 1}`,
          enabled: i % 2 === 0,
          detectorIds: [],
        })
      );

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        method: 'GET',
        body: filteredAutomations,
        headers: {'X-Hits': '50'},
        match: [MockApiClient.matchQuery({query: 'action:slack'})],
      });

      // Click through menus to select action:slack
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(await screen.findByRole('option', {name: 'action'}));
      await userEvent.click(await screen.findByRole('option', {name: 'slack'}));

      // Wait for filtered results to load
      await screen.findByText('Slack Automation 1');

      const rows = screen.getAllByTestId('automation-list-row');

      // Focus on first row to make checkbox visible
      await userEvent.click(rows[0]!);
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);
      expect(firstRowCheckbox).toBeChecked();

      // Select all on page - master checkbox should now be visible since we have a selection
      const masterCheckbox = screen.getAllByRole('checkbox')[0]!;
      await userEvent.click(masterCheckbox);

      // Should show alert with option to select all query results
      expect(screen.getByText(/20 alerts on this page selected/)).toBeInTheDocument();
      const selectAllForQuery = screen.getByText(
        /Select all 50 alerts that match this search query/
      );
      await userEvent.click(selectAllForQuery);

      // Perform an action to verify query-based selection
      await userEvent.click(screen.getByRole('button', {name: 'Delete'}));
      const confirmModal = screen.getByRole('dialog');
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Delete'})); // Confirm

      await waitFor(() => {
        expect(deleteRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/workflows/',
          expect.objectContaining({
            query: {id: undefined, query: 'action:slack', project: [1], type: 'alert'},
          })
        );
      });
    });
  });

  describe('warning indicators', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/users/1/',
        body: UserFixture(),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [
          // Automation with no actions - should show danger
          AutomationFixture({
            id: '1',
            name: 'No Actions Automation',
            actionFilters: [ActionFilterFixture({actions: []})],
          }),
          // Automation with all disabled actions - should show danger
          AutomationFixture({
            id: '2',
            name: 'All Disabled Actions',
            actionFilters: [
              ActionFilterFixture({actions: [ActionFixture({status: 'disabled'})]}),
            ],
          }),
          // Automation with mixed action statuses - should show warning
          AutomationFixture({
            id: '3',
            name: 'Mixed Actions Status',
            actionFilters: [
              ActionFilterFixture({
                actions: [ActionFixture({status: 'disabled'}), ActionFixture()],
              }),
            ],
          }),
        ],
      });
    });

    it('shows different warning messages for different action states', async () => {
      render(<AutomationsList />, {organization});
      await screen.findByText('No Actions Automation');
      await screen.findByText('All Disabled Actions');
      await screen.findByText('Mixed Actions Status');

      const rows = screen.getAllByTestId('automation-list-row');
      expect(rows).toHaveLength(3);

      // Test first automation (no actions) - should show "Invalid" and danger tooltip
      const noActionsRow = rows.find(row =>
        within(row).queryByText('No Actions Automation')
      )!;
      expect(within(noActionsRow).getByText('Invalid')).toBeInTheDocument();
      const noActionsIcon = within(noActionsRow).getAllByRole('img')[0]!; // Get the first img (warning icon)
      await userEvent.hover(noActionsIcon);
      expect(
        await screen.findByText('You must add an action for this alert to run.')
      ).toBeInTheDocument();

      // Test second automation (all disabled) - should show "Invalid" and danger tooltip
      const allDisabledRow = rows.find(row =>
        within(row).queryByText('All Disabled Actions')
      )!;
      expect(within(allDisabledRow).getByText('Invalid')).toBeInTheDocument();
      const allDisabledIcon = within(allDisabledRow).getAllByRole('img')[0]!; // Get the first img (warning icon)
      await userEvent.hover(allDisabledIcon);
      expect(
        await screen.findByText(
          'Alert is invalid because no actions can run. Actions need to be reconfigured.'
        )
      ).toBeInTheDocument();

      // Test third automation (mixed) - should NOT show "Invalid" but show warning tooltip
      const mixedRow = rows.find(row => within(row).queryByText('Mixed Actions Status'))!;
      expect(within(mixedRow).queryByText('Invalid')).not.toBeInTheDocument();
      const mixedIcon = within(mixedRow).getAllByRole('img')[0]!; // Get the first img (warning icon)
      await userEvent.hover(mixedIcon);
      expect(
        await screen.findByText(
          'One or more actions need to be reconfigured in order to run.'
        )
      ).toBeInTheDocument();
    });
  });

  it('disables alert controls without alerts:write permission', async () => {
    const noWriteOrg = OrganizationFixture({access: ['org:read', 'alerts:read']});

    render(<AutomationsList />, {organization: noWriteOrg});
    await screen.findByTestId('automation-list-row');

    const createButton = screen.getByRole('button', {name: 'Create Alert'});
    expect(createButton).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('columnheader', {name: 'Name'})).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Delete'})).not.toBeInTheDocument();
  });

  it('does not enable bulk controls for project-scoped alert writers', async () => {
    const teamAdminOrg = OrganizationFixture({access: ['org:read', 'alerts:read']});
    ProjectsStore.loadInitialData([
      ProjectFixture({...project, access: ['project:read', 'alerts:write']}),
    ]);

    render(<AutomationsList />, {organization: teamAdminOrg});

    expect(await screen.findByRole('button', {name: 'Create Alert'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await screen.findByTestId('automation-list-row');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Delete'})).not.toBeInTheDocument();
  });

  describe('Seer page context', () => {
    /**
     * Renders the list under a component that captures `getLLMContext`, which is
     * how Seer reads the page. Returns a getter for the `alert-list` node's data
     * so each test can assert on what the node actually published.
     */
    function renderAndReadNode() {
      let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
      function Component() {
        ({getLLMContext} = useLLMContext());
        return <AutomationsList />;
      }

      render(<Component />, {organization});

      return () =>
        getLLMContext!().nodes.find(node => node.nodeType === 'alert-list')?.data as
          | Record<string, unknown>
          | undefined;
    }

    it('publishes an alert-list node with the filter state and visible rows', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [AutomationFixture({id: '42', name: 'Checkout latency alert'})],
        headers: {'X-Hits': '1'},
      });

      const readNode = renderAndReadNode();
      await screen.findByText('Checkout latency alert');

      await waitFor(() => {
        const data = readNode();
        expect(data).toBeDefined();
        expect(data!.query).toBe('');
        // Default sort, which lives in the hook rather than the URL.
        expect(data!.sort).toBe('-lastTriggered');
        expect(data!.alertCount).toBe(1);
        expect(data!.contextHint).toEqual(expect.any(String));
        expect(data!.projectSlugs).toEqual(['project-1']);
        expect(data!.displayedAlerts).toBe(
          'id|name|enabled|lastTriggered\n42|Checkout latency alert|true|2025-01-01T00:00:00.000Z'
        );
      });
    });

    it('caps the row sample while still reporting the full total', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: Array.from({length: LLM_CONTEXT_MAX_ROWS + 5}, (_, i) =>
          AutomationFixture({id: `${i}`, name: `Automation ${i}`})
        ),
        headers: {'X-Hits': '400'},
      });

      const readNode = renderAndReadNode();
      await screen.findByText('Automation 0');

      await waitFor(() => {
        const data = readNode();
        // Header row plus exactly LLM_CONTEXT_MAX_ROWS alerts.
        expect((data!.displayedAlerts as string).split('\n')).toHaveLength(
          LLM_CONTEXT_MAX_ROWS + 1
        );
        // The cap does not move the total, so Seer can tell a truncated sample
        // from a complete one and fall back to a tool call.
        expect(data!.alertCount).toBe(400);
      });
    });

    it('publishes the node with an empty sample when nothing matches', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/workflows/',
        body: [],
        headers: {'X-Hits': '0'},
      });

      const readNode = renderAndReadNode();
      await screen.findByText('No alerts found.');

      await waitFor(() => {
        const data = readNode();
        expect(data!.alertCount).toBe(0);
        // Header row only, so an empty list reads as empty rather than missing.
        expect(data!.displayedAlerts).toBe('id|name|enabled|lastTriggered');
      });
    });
  });
});
