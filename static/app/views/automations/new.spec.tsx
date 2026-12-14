import {AutomationFixture} from 'sentry-fixture/automations';
import {IssueStreamDetectorFixture} from 'sentry-fixture/detectors';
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
import {GroupCategory} from 'sentry/types/group';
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
  parseAsAutomationDraft,
  serializeAutomationDraftParams,
} from './automationDraftParams';
import AutomationNewSettings from './new';

jest.mock('sentry/utils/analytics');

describe('AutomationNewSettings', () => {
  const organization = OrganizationFixture();
  const mockMember = MemberFixture({
    user: UserFixture({id: '1', name: 'Moo Deng', email: 'moo.deng@sentry.io'}),
  });

  function reloadForm({router, unmount}: ReturnType<typeof render>) {
    const {pathname, search} = router.location;
    unmount();
    return render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: pathname + search}},
    });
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

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: serializeAutomationDraftParams('/', {
            project: previousProject.id,
            draft,
          }),
        },
      },
    });

    expect(await screen.findByText('first-project')).toBeInTheDocument();
    expect(screen.getByText('second-project')).toBeInTheDocument();
    expect(screen.queryByText('previous-project')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'production'})).toBeInTheDocument();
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

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: serializeAutomationDraftParams('/', {connectedIds: ['123'], draft}),
        },
      },
    });

    expect(
      await screen.findByRole('radio', {name: 'Alert on all issues in all projects'})
    ).toBeChecked();
    expect(screen.queryByText('my-project')).not.toBeInTheDocument();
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

    render(<AutomationNewSettings />, {
      organization: OrganizationFixture({access: ['org:read', 'alerts:read']}),
      initialRouterConfig: {
        location: {
          pathname: '/',
          query: {
            draft: parseAsAutomationDraft.serialize({
              allProjects: true,
              projectIds: [project.id, readOnlyProject.id],
            }),
          },
        },
      },
    });

    expect(
      await screen.findByRole('radio', {name: 'Alert on all issues in selected projects'})
    ).toBeChecked();
    expect(screen.getByText('my-project')).toBeInTheDocument();
    expect(screen.queryByText('read-only-project')).not.toBeInTheDocument();
  });

  it('does not restore the original project after the user clears the selection', async () => {
    const project = ProjectFixture({id: '2', slug: 'original-project'});
    ProjectsStore.loadInitialData([project]);

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/',
          query: {
            project: project.id,
            draft: parseAsAutomationDraft.serialize({projectIds: [], detectorIds: []}),
          },
        },
      },
    });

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
    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Notify on preferred channel'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Notification target type'}),
      'Member'
    );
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
    const form = render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {pathname: serializeAutomationDraftParams('/', {draft})},
      },
    });

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Add action'}),
      'Notify on preferred channel'
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Notification target type'}),
      'Member'
    );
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
    const form = render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {connectedIds: '123'}}},
    });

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
    const pathname = serializeAutomationDraftParams('/', {
      draft: {
        triggers: {
          logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
          conditions: [{type: DataConditionType.FIRST_SEEN_EVENT, comparison: true}],
        },
        actionFilters: [
          {
            logicType: DataConditionGroupLogicType.ALL,
            conditions: [{type: DataConditionType.EVENT_FREQUENCY_COUNT, comparison}],
          },
        ],
      },
    });
    const {router} = render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname}},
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
    const {router} = render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {location: {pathname: '/', query: {referrer}}},
    });
    const addAction = await screen.findByRole('combobox', {name: 'Add action'});
    expect(router.location.query.draft).toBeUndefined();
    await selectEvent.select(addAction, 'Slack');
    await waitFor(() => expect(router.location.query.draft).toContain('slack'));
    expect(router.historyAction).toBe('REPLACE');
    expect(router.location.query.referrer).toBe(referrer);
    expect(screen.queryByText(/draft is too large/i)).not.toBeInTheDocument();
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
    expect(await screen.findByText(/draft is too large/i)).toBeInTheDocument();
    await waitFor(() => expect(router.location.query.draft).toBeUndefined());
    expect(target).toHaveValue(longTarget);

    await userEvent.clear(target);
    await userEvent.paste('#alerts');
    await waitFor(() => expect(router.location.query.draft).toContain('#alerts'));
    expect(screen.queryByText(/draft is too large/i)).not.toBeInTheDocument();
  });

  it('creates an alert from a draft', async () => {
    const post = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      method: 'POST',
      body: AutomationFixture({id: '123'}),
    });

    render(<AutomationNewSettings />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/',
          query: {
            draft: parseAsAutomationDraft.serialize({
              ...getFeedbackAlertDraft({
                organization,
                projects: [],
                selection: PageFiltersFixture(),
              }),
              detectorIds: ['123'],
            }),
          },
        },
      },
    });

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
        'You may not exceed 1000 workflows per organization.',
        {duration: 10000}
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
        'Organization does not allow this action type: slack',
        {duration: 10000}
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
});
