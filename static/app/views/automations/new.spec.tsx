import {AutomationFixture} from 'sentry-fixture/automations';
import {
  AllProjectsDetectorFixture,
  IssueStreamDetectorFixture,
  MetricDetectorFixture,
} from 'sentry-fixture/detectors';
import {GroupFixture} from 'sentry-fixture/group';
import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';
import {
  ActionHandlerFixture,
  DataConditionHandlerFixture,
} from 'sentry-fixture/workflowEngine';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {GroupCategory, type Group} from 'sentry/types/group';
import type {Action} from 'sentry/types/workflowEngine/actions';
import {ActionGroup, ActionType} from 'sentry/types/workflowEngine/actions';
import {
  DataConditionGroupLogicType,
  DataConditionHandlerGroupType,
  DataConditionHandlerSubgroupType,
  DataConditionType,
} from 'sentry/types/workflowEngine/dataConditions';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getFeedbackAlertDraft} from 'sentry/views/feedback/getFeedbackAlertDraft';

import {
  loadAutomationDraftParams,
  type AutomationDraftParams,
  serializeAutomationDraftParams,
} from './automationDraftParams';
import AutomationNewSettings from './new';

jest.mock('sentry/utils/analytics');
jest.unmock('@tanstack/react-pacer');

describe('AutomationNewSettings', () => {
  const organization = OrganizationFixture();
  const mockMember = MemberFixture({
    user: UserFixture({id: '1', name: 'Moo Deng', email: 'moo.deng@sentry.io'}),
  });

  function renderWithParams(params: Partial<AutomationDraftParams>, org = organization) {
    const pathname = serializeAutomationDraftParams('/', params);
    return render(<AutomationNewSettings />, {
      organization: org,
      initialRouterConfig: {location: {pathname}},
    });
  }

  function reloadForm({router, unmount}: ReturnType<typeof render>) {
    const {pathname, search} = router.location;
    unmount();
    return render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: pathname + search}},
    });
  }

  async function addMemberAction() {
    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Notify on preferred channel'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Notification target type'}),
      'Member'
    );
  }

  beforeEach(() => {
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();

    // Available actions (include Slack with a default integration)
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/available-actions/`,
      method: 'GET',
      body: [
        ActionHandlerFixture({
          type: ActionType.SLACK,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [{id: 'slack-1', name: 'My Slack Workspace'}],
        }),
        ActionHandlerFixture({
          type: ActionType.EMAIL,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: undefined,
        }),
        ActionHandlerFixture({
          type: ActionType.DISCORD,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [{id: 'discord-1', name: 'My Discord Server'}],
        }),
        ActionHandlerFixture({
          type: ActionType.MSTEAMS,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [{id: 'msteams-1', name: 'My MS Teams'}],
        }),
        ActionHandlerFixture({
          type: ActionType.PAGERDUTY,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [
            {
              id: 'pagerduty-1',
              name: 'My PagerDuty',
              services: [{id: 'pd-service-1', name: 'PD Service'}],
            },
          ],
        }),
        ActionHandlerFixture({
          type: ActionType.OPSGENIE,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [
            {
              id: 'opsgenie-1',
              name: 'My Opsgenie',
              services: [{id: 'og-team-1', name: 'Ops Team'}],
            },
          ],
        }),
        ActionHandlerFixture({
          type: ActionType.WEBHOOK,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [],
          services: [{slug: 'webhook-service', name: 'Webhook Service'}],
        }),
        ActionHandlerFixture({
          type: ActionType.SENTRY_APP,
          handlerGroup: ActionGroup.OTHER,
          integrations: [],
          sentryApp: {
            id: 'sentry-app-1',
            installationId: 'installation-id',
            installationUuid: 'installation-uuid',
            name: 'My Sentry App',
            status: 0,
          },
        }),
        ActionHandlerFixture({
          type: ActionType.GITHUB,
          handlerGroup: ActionGroup.TICKET_CREATION,
          integrations: [{id: 'github-1', name: 'GitHub Org'}],
        }),
        ActionHandlerFixture({
          type: ActionType.GITHUB_ENTERPRISE,
          handlerGroup: ActionGroup.TICKET_CREATION,
          integrations: [{id: 'github-enterprise-1', name: 'GitHub Enterprise'}],
        }),
        ActionHandlerFixture({
          type: ActionType.JIRA,
          handlerGroup: ActionGroup.TICKET_CREATION,
          integrations: [{id: 'jira-1', name: 'Jira Cloud'}],
        }),
        ActionHandlerFixture({
          type: ActionType.JIRA_SERVER,
          handlerGroup: ActionGroup.TICKET_CREATION,
          integrations: [{id: 'jira-server-1', name: 'Jira Server'}],
        }),
        ActionHandlerFixture({
          type: ActionType.AZURE_DEVOPS,
          handlerGroup: ActionGroup.TICKET_CREATION,
          integrations: [{id: 'azure-1', name: 'Azure DevOps'}],
        }),
        ActionHandlerFixture({
          type: ActionType.PLUGIN,
          handlerGroup: ActionGroup.OTHER,
          integrations: undefined,
        }),
        ActionHandlerFixture({
          type: ActionType.SLACK_STAGING,
          handlerGroup: ActionGroup.NOTIFICATION,
          integrations: [{id: 'slack-staging-1', name: 'My Slack Staging Workspace'}],
        }),
      ],
    });

    // Mock the tags for an organization
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/tags/`,
      method: 'GET',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-conditions/`,
      method: 'GET',
      match: [
        MockApiClient.matchQuery({group: DataConditionHandlerGroupType.ACTION_FILTER}),
      ],
      body: [
        DataConditionHandlerFixture({
          handlerGroup: DataConditionHandlerGroupType.ACTION_FILTER,
          handlerSubgroup: DataConditionHandlerSubgroupType.ISSUE_ATTRIBUTES,
          type: DataConditionType.TAGGED_EVENT,
        }),
        DataConditionHandlerFixture({
          handlerGroup: DataConditionHandlerGroupType.ACTION_FILTER,
          handlerSubgroup: DataConditionHandlerSubgroupType.EVENT_ATTRIBUTES,
          type: DataConditionType.EVENT_ATTRIBUTE,
        }),
      ],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-conditions/`,
      method: 'GET',
      match: [
        MockApiClient.matchQuery({group: DataConditionHandlerGroupType.WORKFLOW_TRIGGER}),
      ],
      body: [
        DataConditionHandlerFixture({
          handlerGroup: DataConditionHandlerGroupType.WORKFLOW_TRIGGER,
        }),
      ],
    });

    // Users/members endpoints fetched by AutomationBuilder for member selectors
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/`,
      method: 'GET',
      body: [mockMember],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'GET',
      body: [mockMember],
    });

    // Detectors list used by EditConnectedMonitors inside the form
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      method: 'GET',
      body: [],
    });

    // Projects for EnvironmentSelector
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      method: 'GET',
      body: [],
    });
  });

  it('creates an automation from scratch and submits successfully', async () => {
    const created = AutomationFixture({id: '123', name: 'New Automation'});
    const post = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: created,
    });

    const {router} = render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '123'}}},
    });

    // Add an action filter (tagged event)
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Add filter'}),
      /tagged event/i
    );
    const tagInput = await screen.findByRole('combobox', {name: 'Tag'});
    await userEvent.click(tagInput);
    await userEvent.paste('env');
    await userEvent.keyboard('{enter}');
    await userEvent.click(screen.getByRole('textbox', {name: 'Value'}));
    await userEvent.paste('prod');

    // Add an action to the block (Slack), also updates the automatic naming
    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.click(screen.getByRole('textbox', {name: 'Target'}));
    await userEvent.paste('#alerts');

    // Add an email action
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Add action'}),
      'Notify on preferred channel'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Notification target type'}),
      'Member'
    );
    await selectEvent.select(screen.getByRole('combobox', {name: 'User'}), /Moo Deng/);

    // Submit the form
    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            name: 'Notify #alerts via Slack, Notify Moo Deng',
            triggers: {
              logicType: 'any-short',
              conditions: [
                {type: 'first_seen_event', comparison: true, conditionResult: true},
                {type: 'issue_resolved_trigger', comparison: true, conditionResult: true},
                {type: 'reappeared_event', comparison: true, conditionResult: true},
                {type: 'regression_event', comparison: true, conditionResult: true},
              ],
              actions: [],
            },
            environment: null,
            actionFilters: [
              {
                logicType: 'all',
                conditions: [
                  {
                    type: 'tagged_event',
                    comparison: {match: 'co', key: 'env', value: 'prod'},
                    conditionResult: true,
                  },
                ],
                actions: [
                  {
                    type: 'slack',
                    config: {
                      targetType: 'specific',
                      targetIdentifier: '',
                      targetDisplay: '#alerts',
                    },
                    integrationId: 'slack-1',
                    data: {},
                    status: 'active',
                  },
                  {
                    type: 'email',
                    config: {
                      targetType: 'user',
                      targetIdentifier: '1',
                      targetDisplay: null,
                    },
                    data: {},
                    status: 'active',
                  },
                ],
              },
            ],
            config: {frequency: 0},
            detectorIds: ['123'],
            enabled: true,
            type: 'alert',
          },
        })
      )
    );

    // Assert navigation to details page
    await waitFor(() =>
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/monitors/alerts/${created.id}/`
      )
    );

    // Verify analytics was called with correct event and payload structure
    expect(trackAnalytics).toHaveBeenCalledWith('automation.created', {
      organization,
      frequency_minutes: expect.any(Number),
      environment: null,
      detectors_count: expect.any(Number),
      trigger_conditions_count: expect.any(Number),
      success: true,
      actions_count: expect.any(Number),
      source: 'full',
    });
  });

  it('submits correct payloads for each action type', async () => {
    const created = AutomationFixture({
      id: '456',
      name: 'Automation with every action type',
    });
    const saveWorkflow = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: created,
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '123'}}},
    });

    const addAction = async (label: string) => {
      await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), label);
    };

    await addAction('Slack');
    await userEvent.click(screen.getByRole('textbox', {name: 'Target'}));
    await userEvent.paste('#alerts');

    await addAction('Slack (Staging)');
    {
      const stagingTargets = screen.getAllByRole('textbox', {name: 'Target'});
      const stagingTarget = stagingTargets.at(-1);
      expect(stagingTarget).toBeDefined();
      await userEvent.click(stagingTarget!);
      await userEvent.paste('#staging-alerts');
    }

    await addAction('Discord');
    await userEvent.click(screen.getByPlaceholderText('channel ID or URL'));
    await userEvent.paste('123');

    await addAction('MS Teams');
    await userEvent.click(screen.getByPlaceholderText('channel name'));
    await userEvent.paste('alerts-team');

    await addAction('Pagerduty');
    await addAction('Opsgenie');

    await addAction('Notify on preferred channel');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Notification target type'}),
      'Member'
    );
    await selectEvent.select(screen.getByRole('combobox', {name: 'User'}), /Moo Deng/);

    await addAction('Send a notification via an integration');
    await addAction('My Sentry App');
    await addAction('GitHub');
    await addAction('GitHub Enterprise');
    await addAction('Jira');
    await addAction('Jira Server');
    await addAction('Azure DevOps');

    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    const EXPECTED_ACTION_PAYLOADS: Partial<Record<ActionType, any>> = {
      slack: {
        type: 'slack',
        integrationId: 'slack-1',
        config: {targetType: 'specific', targetIdentifier: '', targetDisplay: '#alerts'},
      },
      discord: {
        type: 'discord',
        integrationId: 'discord-1',
        config: {targetType: 'specific', targetIdentifier: '123', targetDisplay: null},
      },
      msteams: {
        type: 'msteams',
        integrationId: 'msteams-1',
        config: {
          targetType: 'specific',
          targetIdentifier: '',
          targetDisplay: 'alerts-team',
        },
      },
      pagerduty: {
        type: 'pagerduty',
        integrationId: 'pagerduty-1',
        config: {
          targetType: 'specific',
          targetIdentifier: 'pd-service-1',
          targetDisplay: 'PD Service',
        },
        data: {priority: 'default'},
      },
      opsgenie: {
        type: 'opsgenie',
        integrationId: 'opsgenie-1',
        config: {
          targetType: 'specific',
          targetIdentifier: 'og-team-1',
          targetDisplay: 'Ops Team',
        },
        data: {priority: 'P1'},
      },
      email: {
        type: 'email',
        config: {targetType: 'user', targetIdentifier: '1', targetDisplay: null},
        data: {},
      },
      webhook: {
        type: 'webhook',
        config: {
          targetType: null,
          targetIdentifier: 'webhook-service',
          targetDisplay: null,
        },
      },
      sentry_app: {
        type: 'sentry_app',
        config: {
          targetType: 'sentry_app',
          targetIdentifier: 'sentry-app-1',
          targetDisplay: 'My Sentry App',
        },
      },
      github: {
        type: 'github',
        integrationId: 'github-1',
        config: {targetType: 'specific', targetIdentifier: null, targetDisplay: null},
      },
      github_enterprise: {
        type: 'github_enterprise',
        integrationId: 'github-enterprise-1',
        config: {targetType: 'specific', targetIdentifier: null, targetDisplay: null},
      },
      jira: {
        type: 'jira',
        integrationId: 'jira-1',
        config: {targetType: 'specific', targetIdentifier: null, targetDisplay: null},
      },
      jira_server: {
        type: 'jira_server',
        integrationId: 'jira-server-1',
        config: {targetType: 'specific', targetIdentifier: null, targetDisplay: null},
      },
      vsts: {
        type: 'vsts',
        integrationId: 'azure-1',
        config: {targetType: 'specific', targetIdentifier: null, targetDisplay: null},
      },
      slack_staging: {
        type: 'slack_staging',
        integrationId: 'slack-staging-1',
        config: {
          targetType: 'specific',
          targetIdentifier: '',
          targetDisplay: '#staging-alerts',
        },
      },
    };

    await waitFor(() => expect(saveWorkflow).toHaveBeenCalled());
    const actionsData: Action[] =
      saveWorkflow.mock.calls[0]?.[1]?.data?.actionFilters?.[0]?.actions ?? [];
    expect(actionsData).toHaveLength(Object.keys(EXPECTED_ACTION_PAYLOADS).length);

    actionsData.forEach(action => {
      const expectedAction = EXPECTED_ACTION_PAYLOADS[action.type];
      expect(expectedAction).toBeDefined();
      expect(action).toEqual(expect.objectContaining(expectedAction));
    });
  }, 30000);

  it('sends test notification with project slug from connected monitor', async () => {
    jest.spyOn(toast, 'success');

    const project = ProjectFixture({id: '1', slug: 'my-project'});
    ProjectsStore.loadInitialData([project]);

    const detectorId = '10';
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      method: 'GET',
      body: [IssueStreamDetectorFixture({id: detectorId, projectId: project.id})],
    });

    const testFireAction = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/test-fire-actions/`,
      method: 'POST',
      body: {},
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/alerts/new/`,
          query: {connectedIds: detectorId},
        },
      },
    });

    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Send Test Notification'}));

    await waitFor(() => {
      expect(testFireAction).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            actions: [
              {
                type: ActionType.SLACK,
                integrationId: 'slack-1',
                config: {
                  targetType: 'specific',
                  targetIdentifier: '',
                  targetDisplay: '#alerts',
                },
                data: {},
                status: 'active',
              },
            ],
            projectSlug: 'my-project',
          },
        })
      );
    });

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith('Notification fired!');
    });
  });

  it('shows validation error when submitting with no projects or monitors selected', async () => {
    ProjectsStore.loadInitialData([]);

    const post = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture(),
    });

    render(<AutomationNewSettings />, {organization});

    // Add an action so the builder validation passes
    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');

    // Submit with no projects or monitors selected
    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    // Should show validation error
    expect(
      await screen.findByText(
        'Select at least one project or monitor to create an alert.'
      )
    ).toBeInTheDocument();

    // Should not have submitted
    expect(post).not.toHaveBeenCalled();
  });

  it('pre-selects a project from page filters on first load', async () => {
    const project = ProjectFixture({id: '2', slug: 'my-project', isMember: true});
    ProjectsStore.loadInitialData([project]);
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [Number(project.id)]})
    );

    render(<AutomationNewSettings />, {organization});

    // The project selector should show the pre-selected project
    expect(await screen.findByText('my-project')).toBeInTheDocument();
  });

  it('pre-selects the project from the project query param over page filters', async () => {
    const queryProject = ProjectFixture({id: '2', slug: 'query-project', isMember: true});
    const filterProject = ProjectFixture({
      id: '3',
      slug: 'filter-project',
      isMember: true,
    });
    ProjectsStore.loadInitialData([queryProject, filterProject]);
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [Number(filterProject.id)]})
    );

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {project: queryProject.id}}},
    });

    expect(await screen.findByText('query-project')).toBeInTheDocument();
    expect(screen.queryByText('filter-project')).not.toBeInTheDocument();
  });

  it('falls back to the original project and default triggers for malformed draft JSON', async () => {
    const project = ProjectFixture({id: '2', slug: 'original-project'});
    ProjectsStore.loadInitialData([project]);
    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/', query: {project: project.id, draft: '{"triggers":'}},
      },
    });

    expect(await screen.findByText('original-project')).toBeInTheDocument();
    expect(screen.getByText('A new issue is created')).toBeInTheDocument();
    expect(screen.getByText('An issue is resolved')).toBeInTheDocument();
  });

  it('opens a draft with its projects, environment and conditions', async () => {
    const firstProject = ProjectFixture({
      id: '2',
      slug: 'first-project',
      isMember: true,
      environments: ['production', 'staging'],
    });
    const secondProject = ProjectFixture({id: '3', slug: 'second-project'});
    const previousProject = ProjectFixture({id: '4', slug: 'previous-project'});
    const projects = [firstProject, secondProject, previousProject];
    ProjectsStore.loadInitialData(projects);
    const draft = getFeedbackAlertDraft({
      organization,
      projects,
      selection: PageFiltersFixture({projects: [2, 3], environments: ['production']}),
    });

    renderWithParams({project: previousProject.id, draft});

    expect(await screen.findByText('first-project')).toBeInTheDocument();
    expect(screen.getByText('second-project')).toBeInTheDocument();
    expect(screen.queryByText('previous-project')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Environment'})).toHaveTextContent(
      'production'
    );
    expect(screen.getByText('A new issue is created')).toBeInTheDocument();
    expect(screen.queryByText('An issue is resolved')).not.toBeInTheDocument();
    expect(screen.getByText('feedback')).toBeInTheDocument();
  });

  it('opens a draft on all projects', async () => {
    const projects = [ProjectFixture({id: '2', slug: 'my-project'})];
    ProjectsStore.loadInitialData(projects);
    const draft = getFeedbackAlertDraft({
      organization,
      projects,
      selection: PageFiltersFixture({projects: [ALL_ACCESS_PROJECTS]}),
    });

    renderWithParams({connectedIds: ['123'], draft});

    expect(
      await screen.findByRole('radio', {name: 'Alert on all issues in all projects'})
    ).toBeChecked();
    expect(screen.queryByText('my-project')).not.toBeInTheDocument();
  });

  it('leaves projects unselected when a project writer opens a shared All Projects draft', async () => {
    const projects = [ProjectFixture({access: ['project:read', 'alerts:write']})];
    ProjectsStore.loadInitialData(projects);
    const draft = getFeedbackAlertDraft({
      organization,
      projects,
      selection: PageFiltersFixture({projects: [ALL_ACCESS_PROJECTS]}),
    });

    renderWithParams({draft}, OrganizationFixture({access: ['org:read', 'alerts:read']}));

    expect(await screen.findByText('Select projects')).toBeInTheDocument();
    expect(screen.getByText('feedback')).toBeInTheDocument();
  });

  it('ignores draft projects the user cannot alert on', async () => {
    const project = ProjectFixture({
      id: '2',
      slug: 'my-project',
      isMember: true,
      access: ['project:read', 'alerts:write'],
    });
    const readOnlyProject = ProjectFixture({
      id: '3',
      slug: 'read-only-project',
      access: ['project:read'],
    });
    ProjectsStore.loadInitialData([project, readOnlyProject]);

    renderWithParams(
      {draft: {allProjects: true, projectIds: [project.id, readOnlyProject.id]}},
      OrganizationFixture({access: ['org:read', 'alerts:read']})
    );

    expect(
      await screen.findByRole('radio', {name: 'Alert on all issues in selected projects'})
    ).toBeChecked();
    expect(screen.getByText('my-project')).toBeInTheDocument();
    expect(screen.queryByText('read-only-project')).not.toBeInTheDocument();
  });

  it('does not restore the original project after the user clears the selection', async () => {
    const project = ProjectFixture({id: '2', slug: 'original-project'});
    ProjectsStore.loadInitialData([project]);

    renderWithParams({project: project.id, draft: {projectIds: [], detectorIds: []}});

    expect(await screen.findByText('Select projects')).toBeInTheDocument();
    expect(screen.queryByText('original-project')).not.toBeInTheDocument();
  });

  it('restores specific monitor mode before the first monitor is connected', async () => {
    const form = render(<AutomationNewSettings />, {organization});
    await userEvent.click(
      await screen.findByRole('radio', {name: 'Alert on specific monitors'})
    );
    await waitFor(() =>
      expect(form.router.location.query.draft).toContain('specificMonitors')
    );
    reloadForm(form);
    expect(
      await screen.findByRole('radio', {name: 'Alert on specific monitors'})
    ).toBeChecked();
    expect(screen.getByRole('button', {name: 'Connect Monitors'})).toBeInTheDocument();
  });

  it('keeps the selected member visible when switching from one project to All Projects', async () => {
    const project = ProjectFixture({id: '2', slug: 'other-project', isMember: false});
    ProjectsStore.loadInitialData([project]);
    const url = `/organizations/${organization.slug}/users/`;
    // Without a project filter the API returns only members of My Projects.
    MockApiClient.addMockResponse({url, body: []});
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({project: [project.id]})],
      body: [mockMember],
    });
    const allProjectMembers = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({project: [String(ALL_ACCESS_PROJECTS)]})],
      body: [mockMember],
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {project: project.id}}},
    });
    await addMemberAction();
    await selectEvent.select(screen.getByRole('combobox', {name: 'User'}), /Moo Deng/);
    expect(screen.getByText('Moo Deng')).toBeInTheDocument();

    await userEvent.click(
      screen.getByRole('radio', {name: 'Alert on all issues in all projects'})
    );
    expect(await screen.findByText('Moo Deng')).toBeInTheDocument();
    expect(allProjectMembers).toHaveBeenCalled();
  });

  it('keeps the feedback filter while choosing a member and restores the recipient on reload', async () => {
    const draft = getFeedbackAlertDraft({
      organization,
      projects: [],
      selection: PageFiltersFixture(),
    });
    const form = renderWithParams({draft});

    await addMemberAction();
    await userEvent.click(
      screen.getByRole('radio', {name: 'Alert on all issues in all projects'})
    );

    await waitFor(() => {
      expect(loadAutomationDraftParams(form.router.location.search).draft).toMatchObject({
        allProjects: true,
        triggers: draft.triggers,
        actionFilters: [
          {
            conditions: draft.actionFilters?.[0]?.conditions,
            actions: [
              {type: 'email', config: {targetType: 'user', targetIdentifier: null}},
            ],
          },
        ],
      });
    });

    await selectEvent.select(screen.getByRole('combobox', {name: 'User'}), /Moo Deng/);
    await waitFor(() => {
      const saved = loadAutomationDraftParams(form.router.location.search).draft;
      expect(saved?.actionFilters?.[0]?.actions?.[0]?.config.targetIdentifier).toBe('1');
    });
    expect(form.router.location.query.draft).not.toContain('Moo Deng');
    reloadForm(form);
    expect(await screen.findByText('Moo Deng')).toBeInTheDocument();
    expect(screen.getByText('feedback')).toBeInTheDocument();
  });

  it('keeps private values in the live form and requires the filter value again after reload', async () => {
    const post = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture(),
    });
    const form = renderWithParams({connectedIds: ['123']});

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add filter'}),
      'Event attribute'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Attribute'}),
      'user.email'
    );
    const value = screen.getByRole('textbox', {name: 'Value'});
    await userEvent.click(value);
    await userEvent.paste('user@example.com');
    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.click(screen.getByRole('textbox', {name: 'Notes'}));
    await userEvent.paste('private notes');
    await userEvent.click(screen.getByRole('textbox', {name: 'Target'}));
    await userEvent.paste('#alerts');

    await waitFor(() => expect(form.router.location.query.draft).toContain('#alerts'));
    const locationKey = form.router.location.key;
    await userEvent.type(screen.getByRole('textbox', {name: 'Notes'}), '!');
    expect(form.router.location.key).toBe(locationKey);
    expect(JSON.parse(form.router.location.query.draft as string)).toMatchObject({
      detectorIds: ['123'],
      actionFilters: [
        {
          conditions: [{type: 'event_attribute', comparison: {attribute: 'user.email'}}],
          actions: [{type: 'slack', config: {targetDisplay: '#alerts'}}],
        },
      ],
    });
    expect(form.router.location.query.draft).not.toContain('user@example.com');
    expect(form.router.location.query.draft).not.toContain('private notes');
    expect(JSON.parse(form.router.location.query.draft as string)).not.toHaveProperty(
      'name'
    );
    expect(value).toHaveValue('user@example.com');
    expect(screen.getByRole('textbox', {name: 'Notes'})).toHaveValue('private notes!');

    reloadForm(form);
    expect(await screen.findByRole('textbox', {name: 'Target'})).toHaveValue('#alerts');
    expect(screen.getByRole('textbox', {name: 'Notes'})).toHaveValue('');
    expect(screen.getByRole('textbox', {name: 'Value'})).toHaveValue('');
    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));
    expect(
      await screen.findByText('Ensure all fields are filled in.')
    ).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it('deletes only the selected subfilter from a restored event count condition', async () => {
    const comparison = {
      interval: '1h',
      value: 42,
      filters: [
        {key: 'release', match: 'eq'},
        {key: 'region', match: 'ne'},
      ],
    };
    const {router} = renderWithParams({
      draft: {
        triggers: {
          logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
          conditions: [{type: DataConditionType.FIRST_SEEN_EVENT, comparison: true}],
        },
        actionFilters: [
          {
            logicType: DataConditionGroupLogicType.ALL,
            conditions: [{type: DataConditionType.EVENT_FREQUENCY_COUNT, comparison}],
            actions: [],
          },
        ],
      },
    });

    const remove = await screen.findAllByRole('button', {name: 'Delete Subfilter'});
    const values = screen.getAllByPlaceholderText('value');
    await userEvent.type(values[1]!, 'private-region');
    await userEvent.click(remove[0]!);
    expect(screen.getByRole('textbox', {name: 'Tag'})).toHaveValue('region');
    expect(screen.getByPlaceholderText('value')).toHaveValue('private-region');
    await waitFor(() => {
      const {draft} = loadAutomationDraftParams(router.location.search);
      expect(draft?.actionFilters?.[0]?.conditions[0]?.comparison).toEqual({
        interval: '1h',
        value: 42,
        filters: [{key: 'region', match: 'ne'}],
      });
    });
    expect(router.location.query.draft).not.toContain('private-region');
  });

  it('restores throttling and preserves the other action when deleting a saved block', async () => {
    const form = render(<AutomationNewSettings />, {organization});
    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Slack'
    );
    await userEvent.click(screen.getByRole('button', {name: 'If/Then Block'}));
    const actions = screen.getAllByRole('combobox', {name: 'Add action'});
    await selectEvent.select(actions[1]!, 'Pagerduty');
    await selectEvent.select(screen.getByRole('combobox', {name: 'Severity'}), 'warning');
    await selectEvent.select(
      screen.getByRole('combobox', {name: /Action Throttle/}),
      '30 minutes'
    );
    await waitFor(() =>
      expect(
        loadAutomationDraftParams(form.router.location.search).draft?.frequency
      ).toBe(30)
    );

    const restored = reloadForm(form);
    expect(await screen.findByText('30 minutes')).toBeInTheDocument();
    expect(await screen.findByRole('textbox', {name: 'Target'})).toBeInTheDocument();
    const remove = screen.getAllByRole('button', {name: 'Delete If/Then Block'});
    await userEvent.click(remove[0]!);
    expect(screen.queryByRole('textbox', {name: 'Target'})).not.toBeInTheDocument();
    expect(screen.getByText('warning')).toBeInTheDocument();
    await waitFor(() => {
      const {draft} = loadAutomationDraftParams(restored.router.location.search);
      expect(draft?.actionFilters).toMatchObject([
        {
          actions: [
            {
              type: 'pagerduty',
              integrationId: 'pagerduty-1',
              data: {priority: 'warning'},
            },
          ],
        },
      ]);
    });
  });

  it('measures the actual nuqs URL and preserves other parameters when editing', async () => {
    // nuqs leaves colons unescaped. URLSearchParams would put this over 2,000 characters.
    const referrer = 'a:'.repeat(350);
    const {router} = renderWithParams({referrer});
    const addAction = await screen.findByRole('combobox', {name: 'Add action'});
    expect(router.location.query.draft).toBeUndefined();
    await selectEvent.select(addAction, 'Slack');
    await waitFor(() => expect(router.location.query.draft).toContain('slack'));
    expect(router.historyAction).toBe('REPLACE');
    expect(router.location.query.referrer).toBe(referrer);
  });

  it('removes stale drafts when the URL gets too long and resumes saving after edits', async () => {
    const {router} = render(<AutomationNewSettings />, {organization});
    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Slack'
    );
    await waitFor(() => expect(router.location.query.draft).toContain('slack'));

    const target = screen.getByRole('textbox', {name: 'Target'});
    const longTarget = 'a'.repeat(2000);
    await userEvent.click(target);
    await userEvent.paste(longTarget);
    await waitFor(() => expect(router.location.query.draft).toBeUndefined());
    expect(target).toHaveValue(longTarget);

    await userEvent.clear(target);
    await userEvent.paste('#alerts');
    await waitFor(() => expect(router.location.query.draft).toContain('#alerts'));
  });

  it('creates an alert from a draft', async () => {
    const post = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture({id: '123'}),
    });

    const draft = getFeedbackAlertDraft({
      organization,
      projects: [],
      selection: PageFiltersFixture(),
    });
    renderWithParams({draft: {...draft, detectorIds: ['123']}});

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Slack'
    );
    await userEvent.click(screen.getByRole('textbox', {name: 'Target'}));
    await userEvent.paste('#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({
            detectorIds: ['123'],
            triggers: {
              logicType: 'any-short',
              conditions: [
                {type: 'first_seen_event', comparison: true, conditionResult: true},
              ],
              actions: [],
            },
            actionFilters: [
              expect.objectContaining({
                conditions: [
                  {
                    type: 'issue_category',
                    comparison: {value: GroupCategory.FEEDBACK, include: true},
                    conditionResult: true,
                  },
                ],
                actions: [expect.objectContaining({type: 'slack'})],
              }),
            ],
          }),
        })
      )
    );
  });

  it('pre-selects the first member project when "my projects" is selected', async () => {
    const memberProject = ProjectFixture({
      id: '3',
      slug: 'member-project',
      isMember: true,
    });
    const otherProject = ProjectFixture({
      id: '4',
      slug: 'other-project',
      isMember: false,
    });
    ProjectsStore.loadInitialData([otherProject, memberProject]);
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: []}));

    render(<AutomationNewSettings />, {organization});

    // Should pre-select the member project
    expect(await screen.findByText('member-project')).toBeInTheDocument();
  });

  it('pre-selects a writable project for a team admin', async () => {
    const readOnlyProject = ProjectFixture({
      id: '3',
      slug: 'read-only-project',
      isMember: true,
      access: ['project:read', 'alerts:read'],
    });
    const writableProject = ProjectFixture({
      id: '4',
      slug: 'writable-project',
      isMember: false,
      access: ['project:read', 'alerts:write'],
    });
    ProjectsStore.loadInitialData([readOnlyProject, writableProject]);
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [Number(readOnlyProject.id)]})
    );

    render(<AutomationNewSettings />, {
      organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
    });

    expect(await screen.findByText('writable-project')).toBeInTheDocument();
    expect(screen.queryByText('read-only-project')).not.toBeInTheDocument();
  });

  it('surfaces API error message when automation creation fails', async () => {
    jest.spyOn(toast, 'error');

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      statusCode: 400,
      body: ['You may not exceed 1000 workflows per organization.'],
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '123'}}},
    });

    // Add an action so builder validation passes
    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');

    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'You may not exceed 1000 workflows per organization.'
      );
    });
  });

  it('shows one error toast when creation fails validation', async () => {
    jest.spyOn(toast, 'error');

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      statusCode: 400,
      body: {
        actionFilters: {type: ['Organization does not allow this action type: slack']},
      },
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '123'}}},
    });

    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');

    await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Organization does not allow this action type: slack'
      );
    });
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).not.toHaveBeenCalledWith('Unknown error while saving');
  });

  it('surfaces error details when test notification fails', async () => {
    jest.spyOn(toast, 'error');

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/test-fire-actions/`,
      method: 'POST',
      statusCode: 400,
      body: {actions: [{repo: 'Repository is required'}]},
    });

    render(<AutomationNewSettings />, {organization});

    await selectEvent.select(screen.getByRole('combobox', {name: 'Add action'}), 'Slack');
    await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');
    await userEvent.click(screen.getByRole('button', {name: 'Send Test Notification'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Repository is required');
    });
  });

  describe('breadcrumbs', () => {
    it('renders the parent crumb in the trail and the placeholder name as the page title', async () => {
      render(<AutomationNewSettings />, {organization});

      const alertsCrumb = await screen.findByRole('link', {name: 'Alerts'});
      expect(alertsCrumb).toHaveAttribute(
        'href',
        `/organizations/${organization.slug}/monitors/alerts/`
      );

      expect(
        screen.getByRole('heading', {name: 'New Alert', level: 1})
      ).toBeInTheDocument();

      const trail = alertsCrumb.closest('ol')!;
      expect(within(trail).queryByText('New Alert')).not.toBeInTheDocument();
    });

    it('names the alert from the page title', async () => {
      const form = render(<AutomationNewSettings />, {organization});
      await userEvent.click(await screen.findByText('New Alert'));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Alert Name'}),
        'My new alert{enter}'
      );

      expect(
        screen.getByRole('heading', {name: 'My new alert', level: 1})
      ).toBeInTheDocument();
      await waitFor(() =>
        expect(form.router.location.query.draft).toContain('My new alert')
      );
      reloadForm(form);
      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Add action'}),
        'Slack'
      );
      expect(
        screen.getByRole('heading', {name: 'My new alert', level: 1})
      ).toBeInTheDocument();
    });
  });

  describe('source', () => {
    const project = ProjectFixture({id: '1', slug: 'test-project'});
    const otherProject = ProjectFixture({
      id: '2',
      slug: 'other-project',
      isMember: false,
    });
    const detector1 = MetricDetectorFixture({
      id: '1',
      name: 'Metric Monitor 1',
      type: 'metric_issue',
      projectId: project.id,
    });
    const issueStreamDetector = IssueStreamDetectorFixture({
      id: '100',
      name: 'Issue Stream Detector',
      projectId: project.id,
    });
    const sourceError = 'Select at least one project or monitor to create an alert.';

    async function addSlackAction() {
      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Add action'}),
        'Slack'
      );
      await userEvent.type(screen.getByRole('textbox', {name: 'Target'}), '#alerts');
    }

    beforeEach(() => {
      ProjectsStore.loadInitialData([project, otherProject]);
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [detector1],
      });
    });

    it('clears the source error when restoring a valid specific-monitor selection', async () => {
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/', query: {connectedIds: detector1.id}},
        },
      });
      expect(await screen.findByText(detector1.name)).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on all issues in selected projects'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));
      expect(await screen.findByText(sourceError)).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      );
      expect(await screen.findByText(detector1.name)).toBeInTheDocument();
      expect(screen.queryByText(sourceError)).not.toBeInTheDocument();
    });

    it('keeps the source error when switching to an empty specific-monitor selection', async () => {
      ProjectsStore.loadInitialData([]);
      render(<AutomationNewSettings />, {organization});

      await userEvent.click(await screen.findByRole('button', {name: 'Create Alert'}));
      expect(await screen.findByText(sourceError)).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      );
      expect(screen.getByRole('button', {name: 'Connect Monitors'})).toBeInTheDocument();
      expect(screen.getByText(sourceError)).toBeInTheDocument();
    });

    it('defaults to the selected projects mode when no monitors are connected', async () => {
      render(<AutomationNewSettings />, {organization});

      expect(screen.getByText('Source')).toBeInTheDocument();
      expect(
        await screen.findByRole('radio', {
          name: 'Alert on all issues in selected projects',
        })
      ).toBeChecked();
      expect(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      ).not.toBeChecked();
      expect(screen.getByText('Projects')).toBeInTheDocument();
      expect(screen.getByText(project.slug)).toBeInTheDocument();
    });

    it('disables the all projects option with a message when the user cannot edit', async () => {
      render(<AutomationNewSettings />, {
        organization: OrganizationFixture({access: []}),
      });

      const allProjectsRadio = await screen.findByRole('radio', {
        name: 'Alert on all issues in all projects',
      });
      expect(allProjectsRadio).toBeDisabled();

      await userEvent.hover(screen.getByRole('img', {name: 'Disabled'}));
      expect(await screen.findByText(/owners and managers/)).toBeInTheDocument();
    });

    it('creates an alert on all projects', async () => {
      const allProjectsDetectorRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [AllProjectsDetectorFixture({id: '101'})],
        match: [MockApiClient.matchQuery({per_page: 1})],
      });
      const post = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/`,
        method: 'POST',
        body: AutomationFixture({id: '123'}),
      });
      render(<AutomationNewSettings />, {organization});

      await userEvent.click(
        await screen.findByRole('radio', {name: 'Alert on all issues in all projects'})
      );
      expect(screen.queryByText('Projects')).not.toBeInTheDocument();

      await addSlackAction();
      await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));

      await waitFor(() =>
        expect(post).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({data: expect.objectContaining({detectorIds: ['101']})})
        )
      );
      expect(allProjectsDetectorRequest).toHaveBeenCalled();
    });

    it('connects an existing monitor in specific monitors mode', async () => {
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {location: {pathname: '/'}},
      });

      await userEvent.click(
        await screen.findByRole('radio', {name: 'Alert on specific monitors'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Connect Monitors'}));

      const drawer = await screen.findByRole('complementary', {name: 'Connect Monitors'});
      const allMonitorsList = await within(drawer).findByTestId(
        'drawer-all-monitors-list'
      );
      expect(
        await within(allMonitorsList).findByText(detector1.name)
      ).toBeInTheDocument();

      await userEvent.click(within(drawer).getByRole('button', {name: 'Connect'}));
      const connectedMonitorsList = within(drawer).getByTestId(
        'drawer-connected-monitors-list'
      );
      expect(
        await within(connectedMonitorsList).findByText(detector1.name)
      ).toBeInTheDocument();

      await userEvent.click(within(drawer).getByRole('button', {name: 'Close Drawer'}));
      expect(screen.getByRole('button', {name: 'Edit Monitors'})).toBeInTheDocument();
      expect(screen.getByText(detector1.name)).toBeInTheDocument();
    });

    it('disconnects a connected monitor', async () => {
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/', query: {connectedIds: detector1.id}},
        },
      });

      expect(
        await screen.findByRole('radio', {name: 'Alert on specific monitors'})
      ).toBeChecked();
      expect(await screen.findByText(detector1.name)).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Edit Monitors'}));
      const drawer = await screen.findByRole('complementary', {name: 'Connect Monitors'});
      const connectedMonitorsList = await within(drawer).findByTestId(
        'drawer-connected-monitors-list'
      );
      expect(
        await within(connectedMonitorsList).findByText(detector1.name)
      ).toBeInTheDocument();

      await userEvent.click(
        within(drawer).getAllByRole('button', {name: 'Disconnect'})[0]!
      );
      await waitFor(() =>
        expect(
          within(connectedMonitorsList).queryByText(detector1.name)
        ).not.toBeInTheDocument()
      );

      await userEvent.click(within(drawer).getByRole('button', {name: 'Close Drawer'}));
      expect(screen.getByRole('button', {name: 'Connect Monitors'})).toBeInTheDocument();
    });

    it('selects the projects of connected issue stream monitors', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [issueStreamDetector],
        match: [MockApiClient.matchQuery({id: [issueStreamDetector.id]})],
      });
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/', query: {connectedIds: issueStreamDetector.id}},
        },
      });

      expect(
        await screen.findByRole('radio', {
          name: 'Alert on all issues in selected projects',
        })
      ).toBeChecked();
      expect(await screen.findByText(project.slug)).toBeInTheDocument();
    });

    it('selects all projects mode when connected to the all-projects monitor', async () => {
      const allProjectsDetector = AllProjectsDetectorFixture({id: '101'});
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [allProjectsDetector],
        match: [MockApiClient.matchQuery({id: [allProjectsDetector.id]})],
      });
      const allProjectsDetectorRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [allProjectsDetector],
        match: [MockApiClient.matchQuery({per_page: 1})],
      });
      const post = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/`,
        method: 'POST',
        body: AutomationFixture({id: '123'}),
      });
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/', query: {connectedIds: allProjectsDetector.id}},
        },
      });

      expect(
        await screen.findByRole('radio', {name: 'Alert on all issues in all projects'})
      ).toBeChecked();

      await addSlackAction();
      await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));
      await waitFor(() => expect(post).toHaveBeenCalled());
      expect(allProjectsDetectorRequest).toHaveBeenCalled();
    });

    it.each([
      ['fails', {detail: 'Internal Error'}, 500],
      ['does not return the connected monitor', [], 200],
    ])(
      'shows an error instead of a monitor mode when loading connected monitors %s',
      async (_description, body, statusCode) => {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/detectors/`,
          body,
          statusCode,
          match: [MockApiClient.matchQuery({id: ['101']})],
        });
        render(<AutomationNewSettings />, {
          organization,
          initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '101'}}},
        });

        expect(
          await screen.findByText('There was an error loading data.')
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('radio', {name: 'Alert on all issues in selected projects'})
        ).not.toBeInTheDocument();
      }
    );

    it('switches between modes', async () => {
      render(<AutomationNewSettings />, {organization});

      expect(
        await screen.findByRole('radio', {
          name: 'Alert on all issues in selected projects',
        })
      ).toBeChecked();

      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      );
      expect(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      ).toBeChecked();
      expect(screen.getByRole('button', {name: 'Connect Monitors'})).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on all issues in selected projects'})
      );
      expect(
        screen.getByRole('radio', {name: 'Alert on all issues in selected projects'})
      ).toBeChecked();
      expect(screen.getByText('Projects')).toBeInTheDocument();
    });

    it.each([
      'Alert on all issues in selected projects',
      'Alert on all issues in all projects',
    ])('preserves specific monitors after switching to "%s" and back', async mode => {
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {pathname: '/', query: {connectedIds: detector1.id}},
        },
      });
      expect(await screen.findByText(detector1.name)).toBeInTheDocument();

      await userEvent.click(screen.getByRole('radio', {name: mode}));
      expect(screen.queryByText(detector1.name)).not.toBeInTheDocument();

      // Visiting both other modes must not overwrite the saved monitor selection.
      await userEvent.click(
        screen.getByRole('radio', {
          name:
            mode === 'Alert on all issues in all projects'
              ? 'Alert on all issues in selected projects'
              : 'Alert on all issues in all projects',
        })
      );
      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      );
      expect(await screen.findByText(detector1.name)).toBeInTheDocument();

      // Removing a monitor must replace the saved selection on the next mode switch.
      await userEvent.click(screen.getByRole('button', {name: 'Edit Monitors'}));
      const drawer = await screen.findByRole('complementary', {name: 'Connect Monitors'});
      await userEvent.click(
        (await within(drawer).findAllByRole('button', {name: 'Disconnect'}))[0]!
      );
      await userEvent.click(within(drawer).getByRole('button', {name: 'Close Drawer'}));
      await userEvent.click(screen.getByRole('radio', {name: mode}));
      await userEvent.click(
        screen.getByRole('radio', {name: 'Alert on specific monitors'})
      );
      expect(screen.getByRole('button', {name: 'Connect Monitors'})).toBeInTheDocument();
    });

    it.each([issueStreamDetector, AllProjectsDetectorFixture({id: '101'})])(
      'submits newly connected monitors without restoring issue stream monitor $id',
      async initialDetector => {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/detectors/`,
          body: [initialDetector],
          match: [MockApiClient.matchQuery({id: [initialDetector.id]})],
        });
        const post = MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/workflows/`,
          method: 'POST',
          body: AutomationFixture({id: '123'}),
        });
        render(<AutomationNewSettings />, {
          organization,
          initialRouterConfig: {
            location: {pathname: '/', query: {connectedIds: initialDetector.id}},
          },
        });

        await userEvent.click(
          await screen.findByRole('radio', {name: 'Alert on specific monitors'})
        );
        await userEvent.click(screen.getByRole('button', {name: 'Connect Monitors'}));
        const drawer = await screen.findByRole('complementary', {
          name: 'Connect Monitors',
        });
        await userEvent.click(
          await within(drawer).findByRole('button', {name: 'Connect'})
        );
        await userEvent.click(within(drawer).getByRole('button', {name: 'Close Drawer'}));

        await userEvent.click(
          screen.getByRole('radio', {name: 'Alert on all issues in selected projects'})
        );
        await userEvent.click(
          screen.getByRole('radio', {name: 'Alert on specific monitors'})
        );
        expect(await screen.findByText(detector1.name)).toBeInTheDocument();

        await addSlackAction();
        await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));
        await waitFor(() =>
          expect(post).toHaveBeenCalledWith(
            expect.anything(),
            expect.objectContaining({
              data: expect.objectContaining({detectorIds: [detector1.id]}),
            })
          )
        );
      }
    );

    it('keeps the selected environment when changing projects', async () => {
      ProjectsStore.loadInitialData([
        {...project, environments: ['production']},
        {...otherProject, environments: ['staging']},
      ]);
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [IssueStreamDetectorFixture({id: '200', projectId: otherProject.id})],
        match: [MockApiClient.matchQuery({project: [Number(otherProject.id)]})],
      });
      const post = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/`,
        method: 'POST',
        body: AutomationFixture({id: '123'}),
      });
      render(<AutomationNewSettings />, {organization});

      expect(await screen.findByText(project.slug)).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Environment'}));
      expect(screen.queryByRole('option', {name: 'staging'})).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: 'production'}));

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Projects'}),
        otherProject.slug
      );
      await userEvent.click(screen.getAllByLabelText('Remove item')[0]!);
      expect(screen.getByRole('button', {name: 'Environment'})).toHaveTextContent(
        'production'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Environment'}));
      expect(
        screen.getByRole('option', {name: 'production', selected: true})
      ).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'staging'})).toBeInTheDocument();
      await userEvent.keyboard('{Escape}');

      await addSlackAction();
      await userEvent.click(screen.getByRole('button', {name: 'Create Alert'}));
      await waitFor(() =>
        expect(post).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              detectorIds: ['200'],
              environment: 'production',
            }),
          })
        )
      );
    });

    it('only offers writable projects to a team admin', async () => {
      const writableProject = ProjectFixture({
        id: '3',
        slug: 'writable-project',
        access: ['project:read', 'alerts:write'],
      });
      ProjectsStore.loadInitialData([otherProject, writableProject]);

      render(<AutomationNewSettings />, {
        organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
      });

      expect(await screen.findByText(writableProject.slug)).toBeInTheDocument();
      await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Projects'}));

      expect(screen.getAllByText(writableProject.slug).length).toBeGreaterThan(1);
      expect(screen.queryByText(otherProject.slug)).not.toBeInTheDocument();
    });

    it('defaults to writable projects and disables connecting read-only monitors', async () => {
      const selectedProjects = [1, 2];
      const writableProject = ProjectFixture({
        ...project,
        access: ['project:read', 'alerts:write'],
      });
      const otherWritableProject = ProjectFixture({
        id: '3',
        slug: 'other-writable-project',
        isMember: false,
        access: ['project:read', 'alerts:write'],
      });
      ProjectsStore.loadInitialData([
        writableProject,
        {...otherProject, isMember: true},
        otherWritableProject,
      ]);
      PageFiltersStore.onInitializeUrlState(
        PageFiltersFixture({projects: selectedProjects})
      );
      const detectorsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [detector1],
      });

      const {router} = render(<AutomationNewSettings />, {
        organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
        initialRouterConfig: {
          location: {pathname: '/', query: {project: selectedProjects.map(String)}},
        },
      });

      await userEvent.click(
        await screen.findByRole('radio', {name: 'Alert on specific monitors'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Connect Monitors'}));
      const drawer = await screen.findByRole('complementary', {name: 'Connect Monitors'});

      expect(await within(drawer).findByText(detector1.name)).toBeInTheDocument();
      expect(within(drawer).queryByRole('alert')).not.toBeInTheDocument();
      expect(router.location.query.project).toEqual(['3', '1']);
      expect(detectorsRequest).toHaveBeenCalledTimes(1);
      expect(detectorsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({project: [3, 1]})})
      );
      const readOnlyDetector = MetricDetectorFixture({
        id: '2',
        name: 'Read-only Monitor',
        projectId: otherProject.id,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [detector1, readOnlyDetector],
      });

      await userEvent.click(within(drawer).getByTestId('page-filter-project-selector'));
      await userEvent.click(
        screen.getByRole('checkbox', {name: `Select ${otherProject.slug}`})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

      const readOnlyRow = await within(drawer).findByRole('row', {
        name: /Read-only Monitor/,
      });
      const connectButton = within(readOnlyRow).getByRole('button', {name: 'Connect'});
      expect(connectButton).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(connectButton);
      expect(
        await screen.findByText(
          "You don't have permission to change this monitor's alert connections."
        )
      ).toBeInTheDocument();
      await userEvent.unhover(connectButton);
      expect(within(drawer).queryByRole('alert')).not.toBeInTheDocument();
      const writableRow = within(drawer).getByRole('row', {name: /Metric Monitor 1/});
      expect(within(writableRow).getByRole('button', {name: 'Connect'})).toBeEnabled();

      await userEvent.click(within(drawer).getByRole('button', {name: 'Close Drawer'}));
      await userEvent.click(screen.getByRole('button', {name: 'Connect Monitors'}));
      expect(router.location.query.project).toEqual(['3', '1']);
    });

    it('allows organization writers to select projects without project-level write access', async () => {
      const writableProject = ProjectFixture({
        ...project,
        access: ['project:read', 'alerts:write'],
      });
      const readOnlyProject = ProjectFixture({...otherProject, isMember: true});
      const otherWritableProject = ProjectFixture({
        id: '3',
        slug: 'other-writable-project',
        isMember: false,
        access: ['project:read', 'alerts:write'],
      });
      ProjectsStore.loadInitialData([
        writableProject,
        readOnlyProject,
        otherWritableProject,
      ]);
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1, 2]}));
      const detectorsRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [detector1],
      });

      render(<AutomationNewSettings />, {
        organization: OrganizationFixture({
          access: ['org:read', 'alerts:write'],
          features: ['open-membership'],
        }),
        initialRouterConfig: {location: {pathname: '/', query: {project: ['1', '2']}}},
      });

      await userEvent.click(
        await screen.findByRole('radio', {name: 'Alert on specific monitors'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Connect Monitors'}));
      const drawer = await screen.findByRole('complementary', {name: 'Connect Monitors'});

      expect(await within(drawer).findByText(detector1.name)).toBeInTheDocument();
      expect(detectorsRequest).toHaveBeenCalledTimes(1);
      expect(detectorsRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({project: [1, 2]})})
      );

      await userEvent.click(within(drawer).getByTestId('page-filter-project-selector'));
      expect(screen.getByRole('row', {name: writableProject.slug})).toBeInTheDocument();
      expect(
        screen.getByRole('row', {name: otherWritableProject.slug})
      ).toBeInTheDocument();
      expect(screen.getByRole('row', {name: readOnlyProject.slug})).toBeInTheDocument();
    });
  });

  describe('environment', () => {
    it('groups environments by project membership and selects one', async () => {
      ProjectsStore.loadInitialData([
        ProjectFixture({
          id: '1',
          slug: 'project-1',
          environments: ['prod', 'staging'],
          isMember: true,
        }),
        ProjectFixture({
          id: '2',
          slug: 'project-2',
          environments: ['prod', 'stage'],
          isMember: false,
        }),
      ]);
      render(<AutomationNewSettings />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: serializeAutomationDraftParams('/', {draft: {allProjects: true}}),
          },
        },
      });

      const environment = await screen.findByRole('button', {name: 'Environment'});
      expect(environment).toHaveTextContent('All Environments');
      await userEvent.click(environment);

      const allEnvironments = screen.getByRole('group', {name: 'All Environments'});
      const userProjectEnvironments = screen.getByRole('group', {
        name: 'Environments in My Projects',
      });
      const otherProjectEnvironments = screen.getByRole('group', {
        name: 'Other Environments',
      });
      expect(
        within(allEnvironments).getByRole('option', {name: 'All Environments'})
      ).toBeInTheDocument();
      expect(
        within(userProjectEnvironments).getByRole('option', {name: 'prod'})
      ).toBeInTheDocument();
      expect(
        within(userProjectEnvironments).getByRole('option', {name: 'staging'})
      ).toBeInTheDocument();
      expect(
        within(otherProjectEnvironments).getByRole('option', {name: 'stage'})
      ).toBeInTheDocument();
      // An environment in both groups is only offered once
      expect(
        within(otherProjectEnvironments).queryByRole('option', {name: 'prod'})
      ).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('option', {name: 'prod'}));
      expect(environment).toHaveTextContent('prod');

      await userEvent.click(environment);
      await userEvent.click(screen.getByRole('option', {name: 'All Environments'}));
      expect(environment).toHaveTextContent('All Environments');
    });
  });

  describe('alert preview', () => {
    const previewOrganization = OrganizationFixture({
      features: ['workflow-alert-previews'],
    });
    const previewUrl = `/organizations/${organization.slug}/workflows/preview/`;
    const groupsUrl = `/organizations/${organization.slug}/issues/`;

    function previewResults(groups: Group[]) {
      return [
        {
          results: groups.map(group => ({
            groupId: group.id,
            triggeredAt: '2026-09-24T12:00:00Z',
            isThrottled: false,
          })),
        },
      ];
    }

    beforeEach(() => {
      ProjectsStore.loadInitialData([ProjectFixture({id: '1', isMember: true})]);
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    });

    afterEach(() => {
      try {
        cleanup();
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    it('does not refetch when a configuration change is reverted before the debounce settles', async () => {
      jest.useFakeTimers();
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const previewRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults([]),
      });
      render(<AutomationNewSettings />, {organization: previewOrganization});
      await act(async () => {
        await jest.advanceTimersByTimeAsync(600);
      });
      expect(await screen.findByText('No matching alerts found')).toBeInTheDocument();

      const throttle = screen.getByRole('combobox', {name: /Action Throttle/});
      await user.click(throttle);
      await user.click(screen.getByText('60 minutes'));
      await user.click(throttle);
      await user.click(screen.getByText('Get notified on every trigger'));
      await act(async () => {
        await jest.advanceTimersByTimeAsync(600);
      });

      expect(screen.getByText('No matching alerts found')).toBeInTheDocument();
      expect(previewRequest).toHaveBeenCalledTimes(1);
    });

    it('does not replace the current preview with a late response', async () => {
      const olderResponse = Promise.withResolvers<void>();
      const currentResponse = Promise.withResolvers<void>();
      const group = GroupFixture({id: '123', title: 'Current preview issue'});
      const olderRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        match: [MockApiClient.matchData({config: {frequency: 0}})],
        body: previewResults([]),
        asyncDelay: olderResponse.promise,
      });
      const currentRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        match: [MockApiClient.matchData({config: {frequency: 60}})],
        body: previewResults([group]),
        asyncDelay: currentResponse.promise,
      });
      MockApiClient.addMockResponse({url: groupsUrl, body: [group]});

      render(<AutomationNewSettings />, {organization: previewOrganization});
      await waitFor(() => expect(olderRequest).toHaveBeenCalledTimes(1));
      expect(screen.queryByText('No matching alerts found')).not.toBeInTheDocument();

      await selectEvent.select(
        screen.getByRole('combobox', {name: /Action Throttle/}),
        '60 minutes'
      );
      await waitFor(() => expect(currentRequest).toHaveBeenCalledTimes(1));
      expect(screen.queryByText('No matching alerts found')).not.toBeInTheDocument();
      currentResponse.resolve();
      expect(await screen.findByText('Current preview issue')).toBeInTheDocument();

      await act(async () => {
        olderResponse.resolve();
        await olderResponse.promise;
      });

      expect(screen.getByText('Current preview issue')).toBeInTheDocument();
      expect(screen.queryByText('No matching alerts found')).not.toBeInTheDocument();
    });

    it('hides previous results while loading a changed configuration', async () => {
      const group = GroupFixture({id: '123', title: 'Previous preview issue'});
      MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults([group]),
      });
      MockApiClient.addMockResponse({url: groupsUrl, body: [group]});
      render(<AutomationNewSettings />, {organization: previewOrganization});
      expect(await screen.findByText('Previous preview issue')).toBeInTheDocument();

      const response = Promise.withResolvers<void>();
      const request = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults([]),
        asyncDelay: response.promise,
      });
      await selectEvent.select(
        screen.getByRole('combobox', {name: /Action Throttle/}),
        '60 minutes'
      );
      expect(screen.queryByText('Previous preview issue')).not.toBeInTheDocument();
      await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
      expect(screen.queryByText('Previous preview issue')).not.toBeInTheDocument();
      expect(screen.queryByText('No matching alerts found')).not.toBeInTheDocument();

      response.resolve();
      expect(await screen.findByText('No matching alerts found')).toBeInTheDocument();
    });

    it('waits for incomplete trigger settings before requesting a preview', async () => {
      const previewRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults([]),
      });
      render(<AutomationNewSettings />, {
        organization: previewOrganization,
        initialRouterConfig: {
          location: {
            pathname: serializeAutomationDraftParams('/', {
              project: '1',
              draft: {
                triggers: {
                  logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
                  conditions: [
                    {type: DataConditionType.SEER_ACTIVITY_TRIGGER, comparison: []},
                  ],
                },
                actionFilters: [
                  {
                    logicType: DataConditionGroupLogicType.ALL,
                    conditions: [],
                    actions: [],
                  },
                ],
              },
            }),
          },
        },
      });

      expect(
        await screen.findByText('Complete the alert conditions to see a preview.')
      ).toBeInTheDocument();
      expect(previewRequest).not.toHaveBeenCalled();

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Seer activity stages'}),
        'Coding completed'
      );
      expect(await screen.findByText('No matching alerts found')).toBeInTheDocument();
      expect(previewRequest).toHaveBeenCalledTimes(1);
    });

    it('restores the preview after the projects are cleared and selected again', async () => {
      const group = GroupFixture({id: '123', title: 'Preview issue'});
      MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults([group]),
      });
      MockApiClient.addMockResponse({url: groupsUrl, body: [group]});
      render(<AutomationNewSettings />, {organization: previewOrganization});
      expect(await screen.findByText('Preview issue')).toBeInTheDocument();

      await userEvent.click(screen.getByLabelText('Remove item'));
      expect(
        screen.getByText('Select at least one project to preview this alert.')
      ).toBeInTheDocument();

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Projects'}),
        'project-slug'
      );
      expect(await screen.findByText('Preview issue')).toBeInTheDocument();
    });

    it('paginates issues locally and resets when the alert changes', async () => {
      const groups = Array.from({length: 11}, (_, index) =>
        GroupFixture({id: String(index + 1), title: `Preview issue ${index + 1}`})
      );
      const previewRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults(groups),
      });
      MockApiClient.addMockResponse({
        url: groupsUrl,
        match: [
          MockApiClient.matchQuery({
            group: groups.slice(0, 10).map(group => group.id),
            project: [1],
          }),
        ],
        body: groups.slice(0, 10),
      });
      MockApiClient.addMockResponse({
        url: groupsUrl,
        match: [MockApiClient.matchQuery({group: ['11'], project: [1]})],
        body: groups.slice(10),
      });

      render(<AutomationNewSettings />, {organization: previewOrganization});

      expect(await screen.findByText('Preview issue 1')).toBeInTheDocument();
      expect(screen.getByText('Preview issue 10')).toBeInTheDocument();
      expect(screen.queryByText('Preview issue 11')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Previous'})).toBeDisabled();
      expect(previewRequest).toHaveBeenCalledWith(
        previewUrl,
        expect.objectContaining({
          method: 'POST',
          data: expect.objectContaining({projectIds: [1], config: {frequency: 0}}),
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(await screen.findByText('Preview issue 11')).toBeInTheDocument();
      expect(screen.queryByText('Preview issue 1')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Next'})).toBeDisabled();
      expect(previewRequest).toHaveBeenCalledTimes(1);

      await userEvent.click(screen.getByRole('button', {name: 'Previous'}));
      expect(await screen.findByText('Preview issue 1')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Next'}));
      expect(await screen.findByText('Preview issue 11')).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: previewResults(groups.slice(0, 1)),
      });
      MockApiClient.addMockResponse({
        url: groupsUrl,
        match: [MockApiClient.matchQuery({group: ['1'], project: [1]})],
        body: [groups[0]],
      });
      await selectEvent.select(
        screen.getByRole('combobox', {name: /Action Throttle/}),
        '60 minutes'
      );

      expect(await screen.findByText('Preview issue 1')).toBeInTheDocument();
      expect(screen.queryByText('Preview issue 11')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Next'})).not.toBeInTheDocument();
    });

    it('does not request a project-wide preview for specific monitors', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [MetricDetectorFixture({id: '42', projectId: '1'})],
      });
      const previewRequest = MockApiClient.addMockResponse({
        url: previewUrl,
        method: 'POST',
        body: [],
      });

      render(<AutomationNewSettings />, {
        organization: previewOrganization,
        initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '42'}}},
      });

      expect(
        await screen.findByText(
          'Previews for alerts connected to monitors are not supported.'
        )
      ).toBeInTheDocument();
      expect(previewRequest).not.toHaveBeenCalled();
    });
  });
});
