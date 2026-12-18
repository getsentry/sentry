import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {SeerWorkflowConfigFixture} from 'sentry-fixture/seerWorkflowConfig';

import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import AutomationConfiguration from './detail/configuration';
import AutomationDetail from './detail';
import {InvestigationAutomationForm} from './investigationAutomationForm';

describe('InvestigationAutomationForm', () => {
  const access = [
    ...OrganizationFixture().access,
    'event:read',
    'event:write',
    'member:read',
  ] as const;
  const features = ['seer-automations'];
  // Owners reach every project, members only their own
  const organization = OrganizationFixture({
    features,
    access: [...access],
    orgRole: 'owner',
  });
  const memberOrganization = OrganizationFixture({
    features,
    access: [...access],
    orgRole: 'member',
  });
  const configsUrl = `/organizations/${organization.slug}/seer/workflows/configs/`;
  const integrationsUrl = `/organizations/${organization.slug}/integrations/`;
  const scopes = ['event:read', 'member:read', 'org:read', 'project:read', 'team:read'];
  const config = SeerWorkflowConfigFixture({
    id: '42',
    name: 'Checkout triage',
    strategy: 'scheduled_investigation',
    enabled: false,
    projects: [1],
    environments: ['production'],
    serviceAccount: {scopes, projectIds: [1], allProjects: false, serviceAccountId: '5'},
  });

  // The scope's switch comes first; the service account's appears once its section is open
  function getAllProjectsSwitches() {
    return screen.getAllByRole('checkbox', {name: 'All projects'});
  }

  // Adds a project from the nth "Add projects" menu: 0 is the scope, 1 the service account
  async function addProject(slug: string, menuIndex = 0) {
    await userEvent.click(
      screen.getAllByRole('button', {name: 'Add projects'})[menuIndex]!
    );
    await userEvent.click(screen.getByRole('option', {name: slug}));
    await userEvent.keyboard('{Escape}');
  }

  async function openServiceAccount(summary: RegExp) {
    await userEvent.click(screen.getByRole('button', {name: summary}));
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: integrationsUrl, body: []});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });
    MockApiClient.addMockResponse({url: configsUrl, body: {configs: [config]}});
    // Out of alphabetical order, so defaults can't rely on store order
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '2', slug: 'payments-worker'}),
      ProjectFixture({id: '1', slug: 'checkout-api'}),
    ]);
  });

  describe('create', () => {
    it('defaults to all projects and all environments', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      const {router} = render(
        <InvestigationAutomationForm mode="create" kind="agentic_triage" />,
        {
          organization,
          initialRouterConfig: {
            location: {pathname: '/organizations/org-slug/seer/automations/new/'},
          },
        }
      );

      expect(getAllProjectsSwitches()[0]).toBeChecked();
      expect(screen.getByText('All environments')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(router.location.pathname).toBe(
          '/organizations/org-slug/seer/automations/42/'
        )
      );
      expect(create).toHaveBeenCalledWith(
        configsUrl,
        expect.objectContaining({
          data: {
            cronSchedules: [{crontab: '0 0 * * *', timezone: 'UTC'}],
            strategy: 'scheduled_investigation',
            name: 'Agentic Triage',
            enabled: false,
            actionSettings: {skill: 'agentic_triage'},
            projectIds: [-1],
            environments: [],
            serviceAccount: {scopes, projectIds: [], allProjects: true},
          },
        })
      );
    });

    it('requires a prompt for a custom automation', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="custom" />, {organization});

      expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue(
        'Custom automation'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      expect(
        await screen.findByText('Write a prompt for Seer to run.')
      ).toBeInTheDocument();
      expect(create).not.toHaveBeenCalled();

      await userEvent.type(
        screen.getByRole('textbox', {name: 'Prompt'}),
        '  Summarize new checkout errors  '
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() => expect(create).toHaveBeenCalled());
      expect(create).toHaveBeenCalledWith(
        configsUrl,
        expect.objectContaining({
          data: expect.objectContaining({
            name: 'Custom automation',
            actionSettings: {prompt: 'Summarize new checkout errors'},
          }),
        })
      );
    });

    it('creates a triggered automation after switching how it starts', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/data-conditions/`,
        body: [
          {
            type: 'issue_priority_greater_or_equal',
            handlerGroup: 'action_filter',
            handlerSubgroup: 'issue_attributes',
          },
        ],
      });
      render(<InvestigationAutomationForm mode="create" kind="custom" />, {organization});

      const chooseStart = async (name: string) => {
        await userEvent.click(screen.getByRole('button', {name: 'Starts'}));
        await userEvent.click(screen.getByRole('option', {name}));
      };
      await chooseStart('On a trigger');
      await chooseStart('On a schedule');
      expect(screen.getByRole('combobox', {name: 'Environments'})).toBeInTheDocument();
      await chooseStart('On a trigger');
      await selectEvent.select(
        await screen.findByRole('combobox', {name: 'Add filter'}),
        'Issue priority'
      );

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await addProject('checkout-api');
      await userEvent.type(screen.getByRole('textbox', {name: 'Prompt'}), 'Triage it');
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              strategy: 'triggered_investigation',
              triggers: ['issue.created'],
              issueFilters: [{type: 'issue_priority_greater_or_equal', comparison: 75}],
              projectIds: [1],
              actionSettings: {prompt: 'Triage it'},
            }),
          })
        )
      );
      expect(create.mock.calls[0][1].data).not.toHaveProperty('cronSchedules');
    });

    it('creates an automation for specific projects and an environment', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await addProject('checkout-api');
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Environments'}),
        'production'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              projectIds: [1],
              environments: ['production'],
              serviceAccount: {scopes, projectIds: [1], allProjects: false},
            }),
          })
        )
      );
    });

    it('sends the picked schedule and timezone when creating', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Repeat'}),
        'On specific days{Enter}'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Wed'}));
      fireEvent.change(screen.getByLabelText('Time'), {target: {value: '09:30'}});
      expect(
        screen.getByText('At 09:30 AM, only on Monday and Wednesday')
      ).toBeInTheDocument();
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Timezone'}),
        'New York{Enter}'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              cronSchedules: [{crontab: '30 9 * * 1,3', timezone: 'America/New_York'}],
            }),
          })
        )
      );
    });

    it('saves a pasted tab-separated crontab with spaces', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Repeat'}),
        'Custom{Enter}'
      );
      const crontab = screen.getByRole('textbox', {name: 'Crontab Schedule'});
      await userEvent.clear(crontab);
      await userEvent.click(crontab);
      await userEvent.paste('30\t9\t*\t*\t1-5');
      expect(crontab).toHaveValue('30 9 * * 1-5');

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              cronSchedules: [{crontab: '30 9 * * 1-5', timezone: 'UTC'}],
            }),
          })
        )
      );
    });

    it('blocks saving an invalid crontab', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Repeat'}),
        'Custom{Enter}'
      );
      const crontab = screen.getByRole('textbox', {name: 'Crontab Schedule'});
      await userEvent.clear(crontab);
      await userEvent.type(crontab, 'every day');
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      expect(
        await screen.findByText('Enter a valid crontab schedule, e.g. 0 0 * * *')
      ).toBeInTheDocument();
      expect(create).not.toHaveBeenCalled();
    });

    it('defaults to the first accessible project without all-project access', () => {
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization: memberOrganization,
      });

      expect(getAllProjectsSwitches()[0]).not.toBeChecked();
      expect(getAllProjectsSwitches()[0]).toBeDisabled();
      // First alphabetically, not first in the store
      expect(screen.getByRole('button', {name: 'Remove checkout-api'})).toBeEnabled();
      expect(
        screen.queryByRole('button', {name: 'Remove payments-worker'})
      ).not.toBeInTheDocument();
    });

    it('blocks saving a scope with no projects', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      expect(await screen.findByText('Choose at least one project.')).toBeInTheDocument();
      expect(create).not.toHaveBeenCalled();
    });

    it('blocks users without any projects from creating an automation', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      ProjectsStore.loadInitialData([]);
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization: memberOrganization,
      });

      // No all-project access and nothing to add, so the scope can't be filled
      expect(getAllProjectsSwitches()[0]).toBeDisabled();
      expect(
        screen.getByText('You do not have access to any projects.')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      expect(await screen.findByText('Choose at least one project.')).toBeInTheDocument();
      expect(create).not.toHaveBeenCalled();
    });

    it('shows the API error when creating fails', async () => {
      MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        statusCode: 400,
        body: {detail: 'Automations are limited to 10 per organization.'},
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      // The error toast has the alert role; the inline alert above the form has no role
      const message = 'Automations are limited to 10 per organization.';
      const toast = await screen.findByRole('alert');
      expect(within(toast).getByText(message)).toBeInTheDocument();
      expect(screen.getAllByText(message).filter(el => !toast.contains(el))).toHaveLength(
        1
      );
    });
  });

  describe('scope and service account', () => {
    it('includes scope projects in the service account and locks them', async () => {
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await addProject('checkout-api');
      await openServiceAccount(/1 project · 5 permissions/);

      expect(screen.getByText('Automation scope')).toBeInTheDocument();
      // The lock marks itself disabled with aria-disabled so its tooltip still works
      expect(
        screen.getByRole('button', {name: 'checkout-api is included by automation scope'})
      ).toHaveAttribute('aria-disabled', 'true');
      // Only the scope's own row can remove it
      expect(screen.getAllByRole('button', {name: 'Remove checkout-api'})).toHaveLength(
        1
      );
    });

    it('drops a project from the service account when it leaves the scope, even if it was added manually first', async () => {
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await addProject('checkout-api');
      await openServiceAccount(/1 project · 5 permissions/);

      // Added to the service account by hand, then brought into the scope
      await addProject('payments-worker', 1);
      expect(screen.getByRole('button', {name: 'Remove payments-worker'})).toBeEnabled();
      await addProject('payments-worker');
      expect(
        screen.getByRole('button', {
          name: 'payments-worker is included by automation scope',
        })
      ).toBeInTheDocument();

      // The only remove button left for it is the scope's
      await userEvent.click(screen.getByRole('button', {name: 'Remove payments-worker'}));

      expect(
        screen.getByRole('button', {name: /1 project · 5 permissions/})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Remove payments-worker'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {
          name: 'payments-worker is included by automation scope',
        })
      ).not.toBeInTheDocument();
    });

    it('keeps manually added projects removable and saves them with the scope projects', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await userEvent.click(getAllProjectsSwitches()[0]!);
      await addProject('checkout-api');
      await openServiceAccount(/1 project · 5 permissions/);
      await addProject('payments-worker', 1);

      expect(screen.getByRole('button', {name: 'Remove payments-worker'})).toBeEnabled();
      expect(
        screen.getByRole('button', {name: /2 projects · 5 permissions/})
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              projectIds: [1],
              serviceAccount: {scopes, projectIds: [1, 2], allProjects: false},
            }),
          })
        )
      );
    });

    it('locks the service account to all projects for an all-projects scope', async () => {
      const create = MockApiClient.addMockResponse({
        url: configsUrl,
        method: 'POST',
        body: config,
      });
      render(<InvestigationAutomationForm mode="create" kind="agentic_triage" />, {
        organization,
      });

      await openServiceAccount(/All projects · 5 permissions/);

      const serviceAccountSwitch = getAllProjectsSwitches()[1];
      expect(serviceAccountSwitch).toBeChecked();
      expect(serviceAccountSwitch).toBeDisabled();

      await userEvent.click(screen.getByRole('button', {name: 'Create automation'}));

      await waitFor(() =>
        expect(create).toHaveBeenCalledWith(
          configsUrl,
          expect.objectContaining({
            data: expect.objectContaining({
              projectIds: [-1],
              serviceAccount: {scopes, projectIds: [], allProjects: true},
            }),
          })
        )
      );
    });
  });

  describe('edit', () => {
    function EditForm({editConfig}: {editConfig: typeof config}) {
      return (
        <InvestigationAutomationForm
          mode="edit"
          config={editConfig}
          formId="automation-form"
          formRef={{current: null}}
          onSaved={jest.fn()}
          readOnly={false}
          name={editConfig.name ?? ''}
          setFormHasChanges={jest.fn()}
        />
      );
    }

    const detailRouterConfig = {
      location: {pathname: '/organizations/org-slug/seer/automations/42/'},
      route: '/organizations/:orgId/seer/automations/:automationId/',
      children: [{index: true, element: <AutomationConfiguration />}],
    };

    it('saves the prompt and does not let it be cleared', async () => {
      const promptConfig = {...config, actionSettings: {prompt: 'Summarize new errors'}};
      MockApiClient.addMockResponse({url: configsUrl, body: {configs: [promptConfig]}});
      const update = MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        body: promptConfig,
      });
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      const prompt = screen.getByRole('textbox', {name: 'Prompt'});
      expect(prompt).toHaveValue('Summarize new errors');

      const crontab = screen.getByRole('textbox', {name: 'Crontab Schedule'});
      await userEvent.clear(crontab);
      await userEvent.type(crontab, '30 9 * * 1-5');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => expect(update).toHaveBeenCalledTimes(1));
      expect(update.mock.calls[0]![1].data).toEqual(
        expect.objectContaining({actionSettings: {prompt: 'Summarize new errors'}})
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      await userEvent.type(screen.getByRole('textbox', {name: 'Prompt'}), ' today');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => expect(update).toHaveBeenCalledTimes(2));
      expect(update.mock.calls[1]![1].data).toEqual(
        expect.objectContaining({actionSettings: {prompt: 'Summarize new errors today'}})
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      await userEvent.clear(screen.getByRole('textbox', {name: 'Prompt'}));
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      expect(
        await screen.findByText('Write a prompt for Seer to run.')
      ).toBeInTheDocument();
      expect(update).toHaveBeenCalledTimes(2);
    });

    it('shows a rejected Slack recipient and displays the corrected DM after saving', async () => {
      MockApiClient.addMockResponse({
        url: integrationsUrl,
        body: [OrganizationIntegrationsFixture({id: '15', name: 'Engineering'})],
      });
      const error = 'Slack channel or user not found.';
      MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        statusCode: 400,
        body: {slackChannel: [error]},
      });
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      const recipient = await screen.findByLabelText('Slack channel or user name');
      await userEvent.type(recipient, '@missing');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => expect(recipient).toHaveAttribute('aria-invalid', 'true'));
      expect(recipient).toHaveAccessibleDescription(error);
      expect(recipient).toHaveValue('@missing');

      const saved = {
        ...config,
        slackChannel: {integrationId: '15', channelId: 'U123', channelName: 'Riley'},
      };
      const update = MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        body: saved,
      });
      MockApiClient.addMockResponse({url: configsUrl, body: {configs: [saved]}});
      await userEvent.clear(recipient);
      await userEvent.type(recipient, ' @Riley ');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      const edit = await screen.findByRole('button', {name: 'Edit'});
      expect(screen.getByText('Riley')).toBeInTheDocument();
      expect(await screen.findByText('Engineering')).toBeInTheDocument();
      expect(update).toHaveBeenCalledWith(
        `${configsUrl}42/`,
        expect.objectContaining({
          data: expect.objectContaining({
            slackChannel: {integrationId: '15', channelName: '@Riley'},
          }),
        })
      );
      await userEvent.click(edit);
      expect(
        await screen.findByRole('textbox', {name: 'Slack channel or user name'})
      ).toHaveValue('Riley');
      await userEvent.click(screen.getByRole('button', {name: 'Use a Slack ID'}));
      expect(screen.getByRole('textbox', {name: 'Slack channel or user ID'})).toHaveValue(
        'U123'
      );
    });

    it('locks the form until configuring', async () => {
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      expect(await screen.findByRole('button', {name: 'Add projects'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'Remove checkout-api'})).toBeDisabled();

      await userEvent.click(screen.getByRole('button', {name: 'Edit'}));

      expect(screen.getByRole('button', {name: 'Add projects'})).toBeEnabled();
      expect(screen.getByRole('button', {name: 'Remove checkout-api'})).toBeEnabled();
    });

    it('prefills the saved projects and environment', () => {
      render(<EditForm editConfig={config} />, {organization});

      expect(getAllProjectsSwitches()[0]).not.toBeChecked();
      expect(screen.getByRole('button', {name: 'Remove checkout-api'})).toBeEnabled();
      expect(
        screen.queryByRole('button', {name: 'Remove payments-worker'})
      ).not.toBeInTheDocument();
      expect(screen.getByText('production')).toBeInTheDocument();
    });

    it('shows a saved all-projects scope as All projects', () => {
      render(<EditForm editConfig={{...config, projects: [-1]}} />, {organization});

      expect(getAllProjectsSwitches()[0]).toBeChecked();
      expect(
        screen.queryByRole('button', {name: 'Remove checkout-api'})
      ).not.toBeInTheDocument();
    });

    it('keeps a saved environment outside the presets selectable', async () => {
      render(<EditForm editConfig={{...config, environments: ['canary']}} />, {
        organization,
      });

      expect(screen.getByText('canary')).toBeInTheDocument();

      // Still offered after switching away from it
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Environments'}),
        'staging'
      );
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Environments'}),
        'canary'
      );
      expect(screen.getByText('canary')).toBeInTheDocument();
    });

    it('saves the scope, environments and service account', async () => {
      const update = MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        body: {...config, projects: [1, 2]},
      });
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      await addProject('payments-worker');
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() =>
        expect(update).toHaveBeenCalledWith(
          `${configsUrl}42/`,
          expect.objectContaining({
            data: {
              cronSchedules: [{crontab: '0 10,22 * * *', timezone: 'UTC'}],
              name: 'Checkout triage',
              projectIds: [1, 2],
              environments: ['production'],
              serviceAccount: {scopes, projectIds: [1, 2], allProjects: false},
            },
          })
        )
      );
    });

    it('sends the crontab and timezone when saving', async () => {
      const update = MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        body: config,
      });
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      const crontab = screen.getByRole('textbox', {name: 'Crontab Schedule'});
      await userEvent.clear(crontab);
      await userEvent.type(crontab, '30 9 * * 1-5');
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Timezone'}),
        'New York{Enter}'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() =>
        expect(update).toHaveBeenCalledWith(
          `${configsUrl}42/`,
          expect.objectContaining({
            data: expect.objectContaining({
              cronSchedules: [{crontab: '30 9 * * 1-5', timezone: 'America/New_York'}],
            }),
          })
        )
      );
    });

    it('discards changes when cancelled', async () => {
      const update = MockApiClient.addMockResponse({
        url: `${configsUrl}42/`,
        method: 'PUT',
        body: config,
      });
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      await addProject('payments-worker');
      expect(screen.getByRole('button', {name: 'Remove payments-worker'})).toBeEnabled();

      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

      expect(await screen.findByRole('button', {name: 'Edit'})).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Remove payments-worker'})
      ).not.toBeInTheDocument();
      expect(update).not.toHaveBeenCalled();
    });

    it('enables save only while there are changes', async () => {
      render(<AutomationDetail />, {
        organization,
        initialRouterConfig: detailRouterConfig,
      });

      await userEvent.click(await screen.findByRole('button', {name: 'Edit'}));
      expect(screen.getByRole('button', {name: 'Save'})).toBeDisabled();

      await addProject('payments-worker');
      expect(screen.getByRole('button', {name: 'Save'})).toBeEnabled();

      await userEvent.click(screen.getByRole('button', {name: 'Remove payments-worker'}));
      expect(screen.getByRole('button', {name: 'Save'})).toBeDisabled();
    });
  });
});
