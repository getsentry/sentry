import {
  ActionFilterFixture,
  ActionFixture,
  AutomationFixture,
  DataConditionFixture,
} from 'sentry-fixture/automations';
import {
  IssueStreamDetectorFixture,
  MetricDetectorFixture,
} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ActionHandlerFixture} from 'sentry-fixture/workflowEngine';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {
  ActionGroup,
  ActionType,
  type ActionHandler,
} from 'sentry/types/workflowEngine/actions';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import {
  DataConditionGroupLogicType,
  DataConditionType,
} from 'sentry/types/workflowEngine/dataConditions';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';

import {dataConditionNodesMap} from './components/dataConditionNodes';
import AutomationEdit from './edit';

jest.mock('sentry/utils/analytics');

describe('EditAutomation', () => {
  const automation = AutomationFixture();
  const organization = OrganizationFixture();
  const initialRouterConfig = {
    routes: [
      '/organizations/:orgId/monitors/alerts/:automationId/',
      '/organizations/:orgId/monitors/alerts/:automationId/edit/',
    ],
    location: {
      pathname: `/organizations/${organization.slug}/monitors/alerts/${automation.id}/edit/`,
    },
  } satisfies RouterConfig;

  beforeEach(() => {
    MockApiClient.clearMockResponses();

    // Mock the GET request to fetch automation data
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'GET',
      body: automation,
    });

    // Mock the detectors query (used by ConnectedMonitorsList)
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      method: 'GET',
      body: [],
    });

    // Mock the users query (used for assignee)
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      method: 'GET',
      body: [],
    });

    // Mock data conditions query
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-conditions/`,
      method: 'GET',
      body: [],
    });

    // Mock available actions query
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/available-actions/`,
      method: 'GET',
      body: [],
    });

    // Mock user query
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/${automation.createdBy}/`,
      method: 'GET',
      body: {id: automation.createdBy, name: 'Test User'},
    });

    // Mock the organization tags
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/`,
      method: 'GET',
      body: [],
    });
  });

  it('displays `any` for ANY in the filter logic dropdown', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'GET',
      body: {
        ...automation,
        actionFilters: [
          ActionFilterFixture({logicType: DataConditionGroupLogicType.ANY}),
        ],
      },
    });

    render(<AutomationEdit />, {organization, initialRouterConfig});

    // Wait for the form to load
    expect(await screen.findByRole('button', {name: 'Save'})).toBeInTheDocument();

    const filterLogicType = screen.getByTestId('action-filter-logic-type');
    expect(within(filterLogicType).getByText('any')).toBeInTheDocument();
  });

  it('calls delete mutation when deletion is confirmed', async () => {
    const mockDeleteAutomation = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'DELETE',
    });

    const {router} = render(<AutomationEdit />, {organization, initialRouterConfig});
    renderGlobalModal();

    // Wait for the component to load and display the automation name
    expect(await screen.findByRole('button', {name: 'Delete'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    // Confirm the deletion
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Delete'}));

    expect(mockDeleteAutomation).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/workflows/${automation.id}/`,
      expect.anything()
    );

    // Redirect to the monitors list
    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/monitors/alerts/`
      )
    );
  });

  it('calls update mutation when enabling/disabling automation', async () => {
    const mockUpdateAutomation = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'PUT',
      body: {...automation, enabled: !automation.enabled},
    });

    render(<AutomationEdit />, {organization, initialRouterConfig});

    // Wait for the component to load and display automation actions
    expect(await screen.findByRole('button', {name: 'Disable'})).toBeInTheDocument();

    // Click the toggle button to enable/disable the automation
    await userEvent.click(screen.getByRole('button', {name: 'Disable'}));

    // Verify the mutation was called with correct data
    await waitFor(() => {
      expect(mockUpdateAutomation).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/workflows/${automation.id}/`,
        expect.objectContaining({
          data: {
            id: automation.id,
            name: automation.name,
            enabled: !automation.enabled,
            type: 'alert',
          },
        })
      );
    });

    // Verify the button text has changed to "Enable"
    expect(await screen.findByRole('button', {name: 'Enable'})).toBeInTheDocument();
  });

  it('disables mutations for an all-projects alert without org:write', async () => {
    const alertWriterOrganization = OrganizationFixture({
      access: ['org:read', 'alerts:read', 'alerts:write'],
    });
    const projectScopeRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/project-scope/`,
      body: {projectIds: [], includesAllProjects: true},
    });

    render(<AutomationEdit />, {
      organization: alertWriterOrganization,
      initialRouterConfig,
    });

    await waitFor(() => expect(projectScopeRequest).toHaveBeenCalled());
    expect(screen.getByRole('button', {name: 'Save'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('button', {name: 'Delete'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('button', {name: 'Disable'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('updates automation', async () => {
    const mockUpdateAutomation = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'PUT',
      body: automation,
    });

    const {router} = render(<AutomationEdit />, {organization, initialRouterConfig});

    // Update an existing filter value field
    const valueInput = await screen.findByRole('textbox', {name: 'Value'});
    await userEvent.clear(valueInput);
    await userEvent.type(valueInput, 'updated value');

    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() => {
      expect(mockUpdateAutomation).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({
            actionFilters: expect.arrayContaining([
              expect.objectContaining({
                conditions: expect.arrayContaining([
                  expect.objectContaining({
                    comparison: expect.objectContaining({value: 'updated value'}),
                  }),
                ]),
              }),
            ]),
            type: 'alert',
          }),
        })
      );
    });

    expect(trackAnalytics).toHaveBeenCalledWith('automation.updated', {
      organization,
      frequency_minutes: 1440,
      environment: 'production',
      detectors_count: 1,
      trigger_conditions_count: 1,
      actions_count: 1,
      success: true,
    });

    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/monitors/alerts/${automation.id}/`
      )
    );
  });

  it('shows one error toast when the update fails validation', async () => {
    jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      method: 'PUT',
      statusCode: 400,
      body: {
        actionFilters: {type: ['Organization does not allow this action type: slack']},
      },
    });

    render(<AutomationEdit />, {organization, initialRouterConfig});

    await userEvent.click(await screen.findByRole('button', {name: 'Save'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Organization does not allow this action type: slack'
      );
    });
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).not.toHaveBeenCalledWith('Unknown error while saving');
  });

  describe('breadcrumbs', () => {
    it('renders the parent crumb in the trail and the alert name as the page title', async () => {
      render(<AutomationEdit />, {organization, initialRouterConfig});

      const alertsCrumb = await screen.findByRole('link', {name: 'Alerts'});
      expect(alertsCrumb).toHaveAttribute(
        'href',
        `/organizations/${organization.slug}/monitors/alerts/`
      );

      expect(
        screen.getByRole('heading', {name: automation.name, level: 1})
      ).toBeInTheDocument();

      const trail = alertsCrumb.closest('ol')!;
      expect(within(trail).queryByText(automation.name)).not.toBeInTheDocument();
    });

    it('edits the alert name from the page title', async () => {
      render(<AutomationEdit />, {organization, initialRouterConfig});

      await userEvent.click(await screen.findByText(automation.name));

      const input = screen.getByRole('textbox', {name: 'Alert Name'});
      expect(input).toHaveValue(automation.name);

      await userEvent.clear(input);
      await userEvent.type(input, 'Renamed alert{enter}');

      expect(
        screen.getByRole('heading', {name: 'Renamed alert', level: 1})
      ).toBeInTheDocument();
    });
  });

  describe('initial trigger conditions', () => {
    const everyEventLabel = dataConditionNodesMap.get(
      DataConditionType.EVERY_EVENT
    )?.label;

    if (!everyEventLabel) {
      throw new Error('Every event label not found');
    }

    /**
     * Mock opening the edit form with the given triggers and saving it
     * Returns what the API received
     */
    async function getSubmittedTriggers(triggers: Automation['triggers']) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        method: 'GET',
        body: {...automation, triggers},
      });

      const mockUpdateAutomation = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        method: 'PUT',
        body: automation,
      });

      render(<AutomationEdit />, {organization, initialRouterConfig});

      await userEvent.click(await screen.findByRole('button', {name: 'Save'}));

      await waitFor(() => expect(mockUpdateAutomation).toHaveBeenCalled());

      return mockUpdateAutomation.mock.calls[0][1].data.triggers;
    }

    it('adds an every_event trigger when the automation has no trigger conditions', async () => {
      const submittedTriggers = await getSubmittedTriggers({
        id: '1',
        logicType: DataConditionGroupLogicType.ANY,
        conditions: [],
      });

      expect(submittedTriggers).toEqual(
        expect.objectContaining({
          logicType: DataConditionGroupLogicType.ANY,
          conditions: [
            {
              type: DataConditionType.EVERY_EVENT,
              comparison: true,
              conditionResult: true,
            },
          ],
        })
      );

      expect(screen.getByText(everyEventLabel)).toBeInTheDocument();
    });

    it('adds an every_event trigger when the automation has no trigger group', async () => {
      const submittedTriggers = await getSubmittedTriggers(null);

      expect(submittedTriggers).toEqual(
        expect.objectContaining({
          logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
          conditions: [
            {
              type: DataConditionType.EVERY_EVENT,
              comparison: true,
              conditionResult: true,
            },
          ],
        })
      );

      expect(screen.getByText(everyEventLabel)).toBeInTheDocument();
    });

    it('leaves existing trigger conditions untouched', async () => {
      const submittedTriggers = await getSubmittedTriggers({
        id: '1',
        logicType: DataConditionGroupLogicType.ALL,
        conditions: [
          DataConditionFixture({
            type: DataConditionType.FIRST_SEEN_EVENT,
            comparison: true,
          }),
        ],
      });

      expect(submittedTriggers).toEqual(
        expect.objectContaining({
          logicType: DataConditionGroupLogicType.ALL,
          conditions: [{type: DataConditionType.FIRST_SEEN_EVENT, comparison: true}],
        })
      );

      const firstSeenEventText = dataConditionNodesMap.get(
        DataConditionType.FIRST_SEEN_EVENT
      )?.label;

      if (!firstSeenEventText) {
        throw new Error('First seen event text not found');
      }

      expect(screen.getByText(firstSeenEventText)).toBeInTheDocument();

      expect(screen.queryByText(everyEventLabel)).not.toBeInTheDocument();
    });
  });

  describe('Seer page context', () => {
    /**
     * Renders the edit page under a component that captures `getLLMContext`,
     * which is how Seer reads it. Returns a getter for the `alert-builder`
     * node.
     */
    function renderAndReadNode() {
      let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
      function Component() {
        ({getLLMContext} = useLLMContext());
        return <AutomationEdit />;
      }

      render(<Component />, {organization, initialRouterConfig});

      return () => getLLMContext!().nodes.find(node => node.nodeType === 'alert-builder');
    }

    it('reports an action added but not saved, with its target channel', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/available-actions/`,
        method: 'GET',
        body: [
          ActionHandlerFixture({
            type: ActionType.SLACK,
            handlerGroup: ActionGroup.NOTIFICATION,
            integrations: [{id: 'slack-1', name: 'My Slack Workspace'}],
          }),
        ],
      });

      const readNode = renderAndReadNode();

      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Add action'}),
        'Slack'
      );
      // The saved alert already has a Slack action, so its Target box is on
      // screen too — the one just added is last.
      const targets = screen.getAllByRole('textbox', {name: 'Target'});
      await userEvent.click(targets.at(-1)!);
      await userEvent.paste('#alerts-prod');

      // Deliberately no save: the point is that Seer sees the alert as it is on
      // screen, before it is submitted.
      await waitFor(() => {
        const data = readNode()?.data as Record<string, unknown> | undefined;
        expect(data).toBeDefined();
        expect(data!.mode).toBe('editing');
        expect(data!.actionFilters).toEqual([
          expect.objectContaining({
            actions: expect.arrayContaining([
              expect.objectContaining({type: 'slack', targetDisplay: '#alerts-prod'}),
            ]),
          }),
        ]);
      });
    });

    it('reports triggers from the builder, not the saved alert', async () => {
      // The builder seeds an every_event trigger when the saved alert has no
      // trigger conditions, so the two disagree before the user touches
      // anything — which is exactly what the node has to report.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        method: 'GET',
        body: {
          ...automation,
          triggers: {id: '1', logicType: DataConditionGroupLogicType.ANY, conditions: []},
        },
      });

      const readNode = renderAndReadNode();

      await waitFor(() => {
        const node = readNode();
        expect(node).toBeDefined();
        // Outranks the page nodes rendered beside it.
        expect(node!.priority).toBe(1);
        expect((node!.data as Record<string, unknown>).triggers).toEqual({
          logicType: DataConditionGroupLogicType.ANY,
          conditions: [{type: DataConditionType.EVERY_EVENT, comparison: true}],
        });
      });
    });
  });

  describe('actions', () => {
    const slackActionHandler = ActionHandlerFixture({
      integrations: [{id: 'integration-1', name: 'My Slack Workspace'}],
    });
    const actionHandlers: ActionHandler[] = [
      slackActionHandler,
      ActionHandlerFixture({type: ActionType.EMAIL}),
      ActionHandlerFixture({
        type: ActionType.PAGERDUTY,
        integrations: [
          {
            id: 'integration-1',
            name: 'My PagerDuty',
            services: [{id: 'service-1', name: 'Service 1'}],
          },
        ],
      }),
      ActionHandlerFixture({
        type: ActionType.SENTRY_APP,
        handlerGroup: ActionGroup.OTHER,
        sentryApp: {
          id: 'id',
          installationId: 'installation-id',
          installationUuid: 'installation-uuid',
          name: 'My Sentry App',
          status: 0,
        },
      }),
      ActionHandlerFixture({
        type: ActionType.JIRA,
        handlerGroup: ActionGroup.TICKET_CREATION,
      }),
    ];
    const slackAction = ActionFixture();

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/available-actions/`,
        body: actionHandlers,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        body: {
          ...automation,
          actionFilters: [ActionFilterFixture({conditions: [], actions: [slackAction]})],
        },
      });
    });

    it('offers the available actions except legacy plugins', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/available-actions/`,
        body: [
          ...actionHandlers,
          ActionHandlerFixture({
            type: ActionType.PLUGIN,
            handlerGroup: ActionGroup.OTHER,
            integrations: undefined,
          }),
        ],
      });
      render(<AutomationEdit />, {organization, initialRouterConfig});

      await userEvent.click(await screen.findByRole('combobox', {name: 'Add action'}));

      expect(screen.getAllByRole('option')).toHaveLength(5);
      expect(screen.getByRole('option', {name: 'Slack'})).toBeInTheDocument();
      expect(
        screen.getByRole('option', {name: 'Notify on preferred channel'})
      ).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'Pagerduty'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'My Sentry App'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'Jira'})).toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'Legacy integrations'})
      ).not.toBeInTheDocument();
    });

    it('adds an action', async () => {
      render(<AutomationEdit />, {organization, initialRouterConfig});

      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Add action'}),
        'Notify on preferred channel'
      );

      expect(
        screen.getByRole('combobox', {name: 'Notification target type'})
      ).toBeInTheDocument();
    });

    it('saves edits to an existing action', async () => {
      const mockUpdateAutomation = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        method: 'PUT',
        body: automation,
      });
      render(<AutomationEdit />, {organization, initialRouterConfig});

      await userEvent.type(await screen.findByRole('textbox', {name: 'Tags'}), 's');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() =>
        expect(mockUpdateAutomation).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              actionFilters: [
                expect.objectContaining({
                  actions: [
                    expect.objectContaining({type: ActionType.SLACK, data: {tags: 's'}}),
                  ],
                }),
              ],
            }),
          })
        )
      );
    });

    it('deletes an existing action', async () => {
      render(<AutomationEdit />, {organization, initialRouterConfig});

      expect(await screen.findByRole('textbox', {name: 'Tags'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Delete row'}));

      expect(screen.queryByRole('textbox', {name: 'Tags'})).not.toBeInTheDocument();
    });

    it.each([
      ['is no longer available', []],
      ['is not included in the plan', [ActionHandlerFixture({disabledReason: 'plan'})]],
    ])('flags an action whose handler %s', async (_description, handlers) => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/available-actions/`,
        body: handlers,
      });
      render(<AutomationEdit />, {organization, initialRouterConfig});

      expect(
        await screen.findByText(
          'This action is no longer available. Remove it to save changes.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Delete row'})).toBeInTheDocument();
    });

    it('shows warnings for incompatible actions', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
        body: {
          ...automation,
          detectorIds: ['123'],
          triggers: {
            id: 'triggers',
            logicType: DataConditionGroupLogicType.ANY,
            conditions: [
              DataConditionFixture({
                id: 'condition-1',
                type: DataConditionType.SEER_ACTIVITY_TRIGGER,
                comparison: ['pr_ready_for_review'],
              }),
            ],
          },
          actionFilters: [
            ActionFilterFixture({
              conditions: [],
              actions: [ActionFixture({type: ActionType.JIRA})],
            }),
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [MetricDetectorFixture({id: '123'})],
      });
      render(<AutomationEdit />, {organization, initialRouterConfig});

      expect(
        await screen.findByText(
          'This action is incompatible with the current configuration.'
        )
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Expand'}));
      expect(
        screen.getByText('This action is not supported for Seer activity triggers.')
      ).toBeInTheDocument();
      expect(
        screen.getByText('This action will not fire for metric issues.')
      ).toBeInTheDocument();
    });
  });

  describe('ticket action settings', () => {
    const jiraAction = ActionFixture({
      id: '42',
      type: ActionType.JIRA,
      integrationId: 'int-1',
    });

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/available-actions/`,
        body: [
          ActionHandlerFixture({
            type: ActionType.JIRA,
            handlerGroup: ActionGroup.TICKET_CREATION,
            integrations: [{id: 'int-1', name: 'Jira Cloud'}],
          }),
        ],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/int-1/`,
        body: {
          createIssueConfig: ['project', 'issuetype', 'reporter'].map(name => ({
            name,
            label: name,
            type: 'string',
          })),
        },
      });
    });

    it.each([
      [
        'snake_case keys written by the frontend',
        {
          additional_fields: {project: 'SNAKE', reporter: 'them'},
          dynamic_form_fields: [{name: 'priority', label: 'Priority', type: 'select'}],
        },
        {project: 'SNAKE', reporter: 'them'},
      ],
      [
        'camelCase keys from the API response',
        {
          additionalFields: {project: 'CAMEL', reporter: 'me'},
          dynamicFormFields: [{name: 'camelField', label: 'Camel', type: 'text'}],
        },
        {project: 'CAMEL', reporter: 'me'},
      ],
      [
        'an empty dynamic_form_fields array next to the saved fields',
        {
          additional_fields: {project: 'DIRECT'},
          dynamic_form_fields: [],
          dynamicFormFields: [{name: 'fromSaved', label: 'From Saved', type: 'select'}],
        },
        {project: 'DIRECT'},
      ],
    ])(
      'opens the saved ticket settings with %s',
      async (_description, data, expected) => {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
          body: {
            ...automation,
            actionFilters: [
              ActionFilterFixture({conditions: [], actions: [{...jiraAction, data}]}),
            ],
          },
        });
        render(<AutomationEdit />, {organization, initialRouterConfig});
        renderGlobalModal();

        await userEvent.click(
          await screen.findByRole('button', {name: 'Action Settings'})
        );

        for (const [name, value] of Object.entries(expected)) {
          expect(await screen.findByRole('textbox', {name})).toHaveValue(value);
        }
      }
    );
  });

  it('offers a saved environment that is not in the connected projects', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({
        id: '1',
        slug: 'project-1',
        environments: ['prod'],
        isMember: true,
      }),
      ProjectFixture({id: '2', slug: 'project-2', environments: ['staging']}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/${automation.id}/`,
      body: {...automation, detectorIds: ['10'], environment: 'configured'},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [IssueStreamDetectorFixture({id: '10', projectId: '2'})],
    });
    render(<AutomationEdit />, {organization, initialRouterConfig});

    const environment = await screen.findByRole('button', {name: 'Environment'});
    expect(environment).toHaveTextContent('configured');
    await userEvent.click(environment);

    expect(await screen.findByRole('option', {name: 'staging'})).toBeInTheDocument();
    expect(
      screen.getByRole('option', {name: 'configured', selected: true})
    ).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'prod'})).not.toBeInTheDocument();
  });
});
