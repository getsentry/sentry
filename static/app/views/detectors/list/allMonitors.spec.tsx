import {ActorFixture} from 'sentry-fixture/actor';
import {AutomationFixture} from 'sentry-fixture/automations';
import {ErrorDetectorFixture, MetricDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {
  LLM_CONTEXT_MAX_ROWS,
  useLLMContext,
} from 'sentry/views/seerExplorer/contexts/llmContext';

import AllMonitors from './allMonitors';

describe('DetectorsList', () => {
  const organization = OrganizationFixture({access: ['org:write']});

  beforeEach(() => {
    ProjectsStore.reset();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/users/1/',
      body: UserFixture(),
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/prompts-activity/',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [MetricDetectorFixture({name: 'Detector 1'})],
    });
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
  });

  it('displays all detector info correctly', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [
        MetricDetectorFixture({
          name: 'Detector 1',
          owner: null,
          type: 'metric_issue',
          config: {detectionType: 'percent', comparisonDelta: 10},
          conditionGroup: {
            id: '1',
            logicType: DataConditionGroupLogicType.ALL,
            conditions: [
              {
                comparison: 110,
                conditionResult: DetectorPriorityLevel.HIGH,
                type: DataConditionType.GREATER,
                id: '1',
              },
            ],
          },
          dataSources: [
            {
              id: '1',
              organizationId: '1',
              sourceId: '1',
              type: 'snuba_query_subscription',
              queryObj: {
                snubaQuery: {
                  environment: 'production',
                  aggregate: 'count()',
                  dataset: Dataset.ERRORS,
                  id: '1',
                  query: '',
                  timeWindow: 3600,
                  eventTypes: [EventTypes.ERROR],
                },
                id: '1',
                status: 200,
                subscription: '1',
              },
            },
          ],
        }),
      ],
    });

    render(<AllMonitors />, {organization});
    await screen.findByText('Detector 1');

    const row = screen.getByTestId('detector-list-row');

    // Name
    expect(within(row).getByText('Detector 1')).toBeInTheDocument();
    // Type
    expect(within(row).getByText('Metric')).toBeInTheDocument();

    // Details under name
    expect(within(row).getByText('production')).toBeInTheDocument();
    expect(within(row).getByText('count()')).toBeInTheDocument();
    expect(within(row).getByText('event.type:error')).toBeInTheDocument();
    expect(
      within(row).getByText('10% higher than previous 10 seconds')
    ).toBeInTheDocument();

    // Last issue
    expect(within(row).getByText('RequestError')).toBeInTheDocument();
    expect(within(row).getByText('Last seen')).toBeInTheDocument();
  });

  it('displays connected automations', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [MetricDetectorFixture({id: '1', name: 'Detector 1', workflowIds: ['100']})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/workflows/',
      body: [AutomationFixture({id: '100', name: 'Automation 1', detectorIds: ['1']})],
    });

    render(<AllMonitors />, {organization});
    const row = await screen.findByTestId('detector-list-row');
    expect(await within(row).findByText('1 alert')).toBeInTheDocument();

    // Tooltip should fetch and display the automation name/action
    await userEvent.hover(within(row).getByText('1 alert'));
    expect(await screen.findByText('Automation 1')).toBeInTheDocument();
    expect(await screen.findByText('Slack')).toBeInTheDocument();
  });

  it('can filter by project', async () => {
    const mockDetectorsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/detectors/',
      body: [MetricDetectorFixture({name: 'Detector 1'})],
    });

    render(<AllMonitors />, {organization});

    await screen.findByText('Detector 1');

    expect(mockDetectorsRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: expect.objectContaining({project: [1]})})
    );
  });

  it('allows project-scoped alert writers to create monitors', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', access: ['project:read', 'alerts:write']}),
    ]);

    render(<AllMonitors />, {
      organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
    });

    expect(
      await screen.findByRole('button', {name: 'Create Monitor'})
    ).not.toHaveAttribute('aria-disabled', 'true');
  });

  describe('search', () => {
    it('can filter by type', async () => {
      const mockDetectorsRequestErrorType = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [ErrorDetectorFixture({name: 'Error Detector'})],
        match: [MockApiClient.matchQuery({query: '!type:issue_stream type:error'})],
      });

      render(<AllMonitors />, {organization});
      await screen.findByText('Detector 1');

      // Click through menus to select type:error
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(await screen.findByRole('option', {name: 'type'}));

      const options = await screen.findAllByRole('option');
      expect(options).toHaveLength(4);
      expect(options[0]).toHaveTextContent('error');
      expect(options[1]).toHaveTextContent('metric');
      expect(options[2]).toHaveTextContent('cron');
      expect(options[3]).toHaveTextContent('uptime');
      await userEvent.click(screen.getByText('error'));

      await screen.findByText('Error Detector');
      expect(mockDetectorsRequestErrorType).toHaveBeenCalled();
    });

    it('can filter by assignee', async () => {
      const testUser = UserFixture({id: '2', email: 'test@example.com'});
      const mockDetectorsRequestAssignee = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [
          MetricDetectorFixture({
            name: 'Assigned Detector',
            owner: ActorFixture({id: testUser.id, name: testUser.email, type: 'user'}),
          }),
        ],
        match: [
          MockApiClient.matchQuery({
            query: '!type:issue_stream assignee:test@example.com',
          }),
        ],
      });

      render(<AllMonitors />, {organization});
      await screen.findByText('Detector 1');

      // Click through menus to select assignee
      const searchInput = await screen.findByRole('combobox', {
        name: 'Add a search term',
      });
      await userEvent.type(searchInput, 'assignee:test@example.com{enter}');

      await screen.findByText('Assigned Detector');
      expect(mockDetectorsRequestAssignee).toHaveBeenCalled();
    });

    it('pushes the query without the cursor when searching', async () => {
      const {router} = render(<AllMonitors />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/monitors/', query: {cursor: '0:25:0', sort: 'name'}},
        },
      });
      await screen.findByText('Detector 1');

      await userEvent.type(
        await screen.findByRole('combobox', {name: 'Add a search term'}),
        'assignee:test@example.com{enter}'
      );
      await waitFor(() =>
        expect(router.location.query).toEqual({
          query: 'assignee:test@example.com',
          sort: 'name',
        })
      );
      expect(router.historyAction).toBe('PUSH');
    });

    it('can sort the table', async () => {
      const mockDetectorsRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [MetricDetectorFixture({name: 'Detector 1'})],
      });
      const {router} = render(<AllMonitors />, {organization});
      await screen.findByText('Detector 1');

      // Default sort is latestGroup descending
      expect(mockDetectorsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({sortBy: '-latestGroup'}),
        })
      );

      // Click on Name column header to sort
      await userEvent.click(
        within(
          screen.getByRole('columnheader', {name: 'Select all on page Name'})
        ).getByRole('button')
      );

      await waitFor(() => {
        expect(mockDetectorsRequest).toHaveBeenLastCalledWith(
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
        expect(mockDetectorsRequest).toHaveBeenLastCalledWith(
          expect.anything(),
          expect.objectContaining({query: expect.objectContaining({sortBy: '-name'})})
        );
      });
      expect(router.location.query.sort).toBe('-name');
    });
  });

  describe('Seer page context', () => {
    /**
     * Renders the list under a component that captures `getLLMContext`, which is
     * how Seer reads the page. Returns a getter for the `monitor-list` node's
     * data so each test can assert on what the node actually published.
     */
    function renderAndReadNode() {
      let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
      function Component() {
        ({getLLMContext} = useLLMContext());
        return <AllMonitors />;
      }

      render(<Component />, {organization});

      return () =>
        getLLMContext!().nodes.find(node => node.nodeType === 'monitor-list')?.data as
          | Record<string, unknown>
          | undefined;
    }

    it('publishes a monitor-list node with the filter state and visible rows', async () => {
      // Rows report the project slug, which means resolving detector.projectId
      // through ProjectsStore.
      ProjectsStore.loadInitialData([ProjectFixture({id: '1', slug: 'project-slug'})]);
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [MetricDetectorFixture({id: '42', name: 'Checkout latency'})],
        headers: {'X-Hits': '1'},
      });

      const readNode = renderAndReadNode();
      await screen.findByText('Checkout latency');

      await waitFor(() => {
        const data = readNode();
        expect(data).toBeDefined();
        expect(data!.query).toBe('');
        // Default sort, which lives in the hook rather than the URL.
        expect(data!.sort).toBe('-latestGroup');
        expect(data!.monitorCount).toBe(1);
        expect(data!.contextHint).toEqual(expect.any(String));
        expect(data!.projectSelectionInstruction).toEqual(expect.any(String));
        expect(data!.displayedMonitors).toBe(
          'id|name|type|enabled|project\n42|Checkout latency|metric_issue|true|project-slug'
        );
      });
    });

    it('caps the row sample while still reporting the full total', async () => {
      const detectors = Array.from({length: LLM_CONTEXT_MAX_ROWS + 5}, (_, i) =>
        MetricDetectorFixture({id: `${i}`, name: `Detector ${i}`})
      );
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: detectors,
        headers: {'X-Hits': '400'},
      });

      const readNode = renderAndReadNode();
      await screen.findByText('Detector 0');

      await waitFor(() => {
        const data = readNode();
        // Header row plus exactly LLM_CONTEXT_MAX_ROWS monitors.
        expect((data!.displayedMonitors as string).split('\n')).toHaveLength(
          LLM_CONTEXT_MAX_ROWS + 1
        );
        // The total is unaffected by the cap, so Seer can tell a truncated
        // sample from a complete one and fall back to a tool call.
        expect(data!.monitorCount).toBe(400);
      });
    });
  });

  describe('bulk actions', () => {
    beforeEach(() => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/users/1/',
        body: UserFixture(),
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {},
      });
      // Set up multiple detectors with different states
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [
          MetricDetectorFixture({
            id: '1',
            name: 'Enabled Detector',
            workflowIds: [],
            enabled: true,
          }),
          MetricDetectorFixture({
            id: '2',
            name: 'Disabled Detector',
            workflowIds: [],
            enabled: false,
          }),
          MetricDetectorFixture({
            id: '3',
            name: 'Another Enabled Detector',
            workflowIds: [],
            enabled: true,
          }),
        ],
      });
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    });

    it('tells Seer which monitors are selected', async () => {
      let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
      function Component() {
        ({getLLMContext} = useLLMContext());
        return <AllMonitors />;
      }
      const readSelection = () =>
        getLLMContext!()
          .nodes.find(node => node.nodeType === 'monitor-list')
          ?.children.find(node => node.nodeType === 'selection')?.data;

      render(<Component />, {organization});
      await screen.findByText('Enabled Detector');
      expect(readSelection()).toBeUndefined();

      const rows = screen.getAllByTestId('detector-list-row');
      await userEvent.click(within(rows[0]!).getByRole('checkbox'));

      await waitFor(() =>
        expect(readSelection()).toEqual(
          expect.objectContaining({
            itemType: 'monitor',
            selectedCount: 1,
            allSelected: false,
            selectedItems: [expect.objectContaining({id: '1', name: 'Enabled Detector'})],
          })
        )
      );
    });

    it('can select detectors', async () => {
      render(<AllMonitors />, {organization});
      await screen.findByText('Enabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      expect(rows).toHaveLength(3);

      // Initially no checkboxes should be checked
      let checkboxes = screen.getAllByRole('checkbox');
      checkboxes.forEach(checkbox => {
        expect(checkbox).not.toBeChecked();
      });

      // Select first detector
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);
      expect(firstRowCheckbox).toBeChecked();

      // Master checkbox should be in indeterminate state
      const masterCheckbox = screen.getAllByRole('checkbox')[0] as HTMLInputElement; // First checkbox is the master
      expect(masterCheckbox.indeterminate).toBe(true);

      // Should not show Enable button since we have no disabled detectors selected
      expect(screen.queryByRole('button', {name: 'Enable'})).not.toBeInTheDocument();
      // Should show Disable button since we have enabled detectors selected
      expect(screen.getByRole('button', {name: 'Disable'})).toBeInTheDocument();
      // Should always show Delete button
      expect(screen.getByRole('button', {name: 'Delete'})).toBeInTheDocument();

      // Select master checkbox to select all on page
      await userEvent.click(masterCheckbox);
      expect(masterCheckbox).toBeChecked();

      // // All checkboxes should be checked
      checkboxes = screen.getAllByRole('checkbox');
      checkboxes.forEach(checkbox => {
        expect(checkbox).toBeChecked();
      });

      // Should show Enable button since we have disabled detectors
      expect(screen.getByRole('button', {name: 'Enable'})).toBeInTheDocument();
      // Should show Disable button since we have enabled detectors
      expect(screen.getByRole('button', {name: 'Disable'})).toBeInTheDocument();
      // Should always show Delete button
      expect(screen.getByRole('button', {name: 'Delete'})).toBeInTheDocument();
    });

    it('can enable selected detectors with confirmation', async () => {
      const updateRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        method: 'PUT',
        body: {},
      });

      render(<AllMonitors />, {organization});
      renderGlobalModal();

      await screen.findByText('Disabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const disabledRow = rows.find(row => within(row).queryByText('Disabled Detector'));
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
          '/organizations/org-slug/detectors/',
          expect.objectContaining({
            data: {enabled: true},
            query: {id: ['2'], query: undefined, project: undefined},
          })
        );
      });
    });

    it('shows the error from the API when enabling fails', async () => {
      const toastError = jest.spyOn(toast, 'error');
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        method: 'PUT',
        statusCode: 400,
        body: {detail: "This would exceed your plan's limit of 3 metric monitors."},
      });

      render(<AllMonitors />, {organization});
      renderGlobalModal();

      await screen.findByText('Disabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const disabledRow = rows.find(row => within(row).queryByText('Disabled Detector'));
      await userEvent.click(within(disabledRow!).getByRole('checkbox'));
      await userEvent.click(screen.getByRole('button', {name: 'Enable'}));
      await userEvent.click(
        within(screen.getByRole('dialog')).getByRole('button', {name: 'Enable'})
      );

      await waitFor(() => {
        expect(toastError).toHaveBeenCalledWith(
          "This would exceed your plan's limit of 3 metric monitors."
        );
      });
      toastError.mockRestore();
    });

    it('can disable selected detectors with confirmation', async () => {
      const updateRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        method: 'PUT',
        body: {},
      });

      render(<AllMonitors />, {organization});
      renderGlobalModal();
      await screen.findByText('Enabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const enabledRow = rows.find(row => within(row).queryByText('Enabled Detector'));
      const enabledCheckbox = within(enabledRow!).getByRole('checkbox');
      await userEvent.click(enabledCheckbox);

      // Click Disable button
      await userEvent.click(screen.getByRole('button', {name: 'Disable'}));

      // Should show confirmation modal
      const confirmModal = await screen.findByRole('dialog');
      expect(
        screen.getByText(/Are you sure you want to disable this/)
      ).toBeInTheDocument();

      // Confirm the action
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Disable'}));

      await waitFor(() => {
        expect(updateRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/detectors/',
          expect.objectContaining({
            data: {enabled: false},
            query: {id: ['1'], query: undefined, project: undefined},
          })
        );
      });
    });

    it('can delete selected detectors with confirmation', async () => {
      const deleteRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        method: 'DELETE',
        body: {},
      });

      render(<AllMonitors />, {organization});
      renderGlobalModal();
      await screen.findByText('Enabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);

      // Click Delete button
      await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

      // Should show confirmation modal
      const confirmModal = await screen.findByRole('dialog');
      expect(
        screen.getByText(/Are you sure you want to delete this/)
      ).toBeInTheDocument();

      // Confirm the action
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Delete'}));

      await waitFor(() => {
        expect(deleteRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/detectors/',
          expect.objectContaining({
            query: {id: ['1'], query: undefined, project: undefined},
          })
        );
      });
    });

    it('can not delete system-created detectors', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: [ErrorDetectorFixture({name: 'System Created Detector'})],
      });
      render(<AllMonitors />, {organization});
      await screen.findByText('System Created Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);

      // Verify that delete button is disabled
      expect(screen.getByRole('button', {name: 'Delete'})).toBeDisabled();
    });

    it('shows option to select all query results when page is selected', async () => {
      const deleteRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        method: 'DELETE',
        body: {},
      });

      render(<AllMonitors />, {organization});
      renderGlobalModal();

      const testUser = UserFixture({id: '2', email: 'test@example.com'});
      // Mock the filtered search results - this will be used when search is applied
      const filteredDetectors = Array.from({length: 3}, (_, i) =>
        MetricDetectorFixture({
          id: `filtered-${i}`,
          name: `Assigned Detector ${i + 1}`,
          owner: ActorFixture({id: testUser.id, name: testUser.email, type: 'user'}),
        })
      );

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/detectors/',
        body: filteredDetectors,
        headers: {'X-Hits': '10'},
        match: [
          MockApiClient.matchQuery({
            query: '!type:issue_stream assignee:test@example.com',
          }),
        ],
      });

      // Click through menus to select assignee
      const searchInput = await screen.findByRole('combobox', {
        name: 'Add a search term',
      });
      await userEvent.type(searchInput, 'assignee:test@example.com{enter}');

      // Wait for filtered results to load
      await screen.findByText('Assigned Detector 1');

      const rows = screen.getAllByTestId('detector-list-row');

      // Focus on first row to make checkbox visible
      await userEvent.click(rows[0]!);
      const firstRowCheckbox = within(rows[0]!).getByRole('checkbox');
      await userEvent.click(firstRowCheckbox);
      expect(firstRowCheckbox).toBeChecked();

      // Select all on page - master checkbox should now be visible since we have a selection
      const masterCheckbox = screen.getAllByRole('checkbox')[0]!;
      await userEvent.click(masterCheckbox);

      // Should show alert with option to select all query results
      expect(screen.getByText(/3 monitors on this page selected/)).toBeInTheDocument();
      const selectAllForQuery = screen.getByRole('button', {
        name: /Select all 10 monitors that match this search query/,
      });
      await userEvent.click(selectAllForQuery);

      // Perform an action to verify query-based selection
      await userEvent.click(screen.getByRole('button', {name: 'Delete'}));
      const confirmModal = await screen.findByRole('dialog');
      await userEvent.click(within(confirmModal).getByRole('button', {name: 'Delete'})); // Confirm

      await waitFor(() => {
        expect(deleteRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/detectors/',
          expect.objectContaining({
            query: {id: undefined, query: 'assignee:test@example.com', project: [1]},
          })
        );
      });
    });

    it('disables action buttons when user does not have permissions', async () => {
      const noPermsOrganization = OrganizationFixture({access: []});
      render(<AllMonitors />, {organization: noPermsOrganization});
      renderGlobalModal();

      await screen.findByText('Disabled Detector');

      const rows = screen.getAllByTestId('detector-list-row');
      const disabledRow = rows.find(row => within(row).queryByText('Disabled Detector'));
      const disabledCheckbox = within(disabledRow!).getByRole('checkbox');
      await userEvent.click(disabledCheckbox);
      const enabledRow = rows.find(row => within(row).queryByText('Enabled Detector'));
      const enabledCheckbox = within(enabledRow!).getByRole('checkbox');
      await userEvent.click(enabledCheckbox);

      expect(screen.getByRole('button', {name: 'Enable'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'Disable'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'Delete'})).toBeDisabled();
    });
  });
});
