import {AutomationFixture} from 'sentry-fixture/automations';
import {IssueStreamDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {TeamFixture} from 'sentry-fixture/team';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import {
  DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
  RuleAction,
} from 'sentry/views/projectInstall/issueAlertOptions';

import {useScmProjectDetails} from './useScmProjectDetails';

const pythonPlatform: OnboardingSelectedSDK = {
  key: 'python',
  name: 'Python',
  language: 'python',
  type: 'language',
  link: 'https://docs.sentry.io/platforms/python/',
  category: 'popular',
};

describe('useScmProjectDetails', () => {
  const organization = OrganizationFixture();
  const adminTeam = TeamFixture({slug: 'admin-team', access: ['team:admin']});

  function renderDetails(
    overrides: Partial<Parameters<typeof useScmProjectDetails>[0]> = {}
  ) {
    return renderHookWithProviders(
      () =>
        useScmProjectDetails({
          selectedPlatform: pythonPlatform,
          selectedRepository: undefined,
          projectDetailsForm: {projectName: 'my-project'},
          onComplete: jest.fn(),
          ...overrides,
        }),
      {organization}
    );
  }

  beforeEach(() => {
    TeamStore.reset();
    // useCreateNotificationAction queries messaging integrations on mount.
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.restoreAllMocks();
  });

  it('requires an integration channel when notifying via integration', async () => {
    TeamStore.loadInitialData([adminTeam]);
    ProjectsStore.loadInitialData([]);
    const onComplete = jest.fn();

    const {result} = renderDetails({onComplete});

    act(() => result.current.form.setFieldValue('notifyViaIntegration', true));
    await act(() => result.current.form.handleSubmit());

    expect(onComplete).not.toHaveBeenCalled();
    expect(result.current.form.state.fieldMeta.channel?.errors).toEqual([
      expect.objectContaining({
        message: 'Please provide an integration channel for alert notifications',
      }),
    ]);
  });

  it('is not ready while teams are still loading', () => {
    // TeamStore starts in its loading state with no teams, as during the
    // initial fetch.
    TeamStore.reset();
    ProjectsStore.loadInitialData([]);

    const {result} = renderDetails();

    expect(result.current.defaultTeamSlug).toBeUndefined();
    expect(result.current.isReady).toBe(false);
  });

  it('defaults the team to the first admin team once teams have loaded', () => {
    TeamStore.loadInitialData([adminTeam]);
    ProjectsStore.loadInitialData([]);

    const {result} = renderDetails();

    expect(result.current.defaultTeamSlug).toBe(adminTeam.slug);
    expect(result.current.isReady).toBe(true);
  });

  describe('notification action persist/restore/reuse', () => {
    const slackIntegration = OrganizationIntegrationsFixture({
      id: '10',
      name: 'eng-workspace',
      status: 'active',
      provider: {
        key: 'slack',
        slug: 'slack',
        name: 'Slack',
        canAdd: true,
        canDisable: false,
        features: [],
        aspects: {},
      },
    });

    beforeEach(() => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: [slackIntegration],
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/`,
        body: organization,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/teams/`,
        body: [],
      });
      TeamStore.loadInitialData([adminTeam]);
      ProjectsStore.loadInitialData([]);
    });

    it('sends the picked channel and saves the selection on submit', async () => {
      const createdProject = ProjectFixture({slug: 'my-project', platform: 'python'});

      const projectRequest = MockApiClient.addMockResponse({
        url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        method: 'POST',
        body: createdProject,
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [IssueStreamDetectorFixture({projectId: createdProject.id})],
      });
      const workflowRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/`,
        method: 'POST',
        body: AutomationFixture(),
      });

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
        },
        onComplete,
      });

      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );

      act(() => {
        result.current.form.setFieldValue('notifyViaIntegration', true);
        result.current.form.setFieldValue('channel', {
          label: '#eng',
          value: '#eng',
          channelId: 'C123',
          channelName: '#eng',
        });
      });

      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());

      expect(projectRequest).toHaveBeenCalledWith(
        `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        expect.objectContaining({data: expect.objectContaining({default_rules: false})})
      );
      expect(workflowRequest).toHaveBeenCalledTimes(1);
      expect(workflowRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/workflows/`,
        expect.objectContaining({
          data: expect.objectContaining({
            name: 'Send a notification for high priority issues',
            triggers: {
              logicType: 'any-short',
              conditions: [
                {
                  type: 'new_high_priority_issue',
                  comparison: true,
                  conditionResult: true,
                },
                {
                  type: 'existing_high_priority_issue',
                  comparison: true,
                  conditionResult: true,
                },
              ],
            },
            actionFilters: [
              expect.objectContaining({
                actions: [
                  expect.objectContaining({type: 'email'}),
                  expect.objectContaining({
                    type: 'slack',
                    integrationId: slackIntegration.id,
                    config: expect.objectContaining({
                      targetIdentifier: 'C123',
                      targetDisplay: '#eng',
                    }),
                  }),
                ],
              }),
            ],
          }),
        })
      );

      const {projectDetailsForm: submittedForm} = onComplete.mock.calls[0][0];
      expect(submittedForm.notificationSelection).toEqual({
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      });
    });

    it('does not persist a notificationSelection when alerts are turned off', async () => {
      const createdProject = ProjectFixture({slug: 'my-project', platform: 'python'});

      MockApiClient.addMockResponse({
        url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        method: 'POST',
        body: createdProject,
      });

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: {
            ...DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
            alertSetting: RuleAction.CREATE_ALERT_LATER,
          },
        },
        onComplete,
      });

      // The integration checkbox stays selected in hook state even though the
      // notification picker is hidden while alerts are off.
      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );
      act(() => {
        result.current.form.setFieldValue('notifyViaIntegration', true);
        result.current.form.setFieldValue('channel', {label: '#eng', value: '#eng'});
      });

      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());

      // No notification UI was shown, so the snapshot must not carry a
      // selection (it would otherwise force the restore gate on a later visit).
      const {projectDetailsForm: submittedForm} = onComplete.mock.calls[0][0];
      expect(submittedForm.notificationSelection).toBeUndefined();
    });

    it('reuses the project when the user returns with the same notification action', async () => {
      const existingProject = ProjectFixture({slug: 'my-project', platform: 'python'});
      ProjectsStore.loadInitialData([existingProject]);

      const persistedSelection = {
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      };

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          // alertRuleConfig must match the in-use defaults so nothingChanged is true.
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        createdProjectSlug: existingProject.slug,
        selectedPlatform: pythonPlatform,
        onComplete,
      });

      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );

      // No change to the form; the project should be reused.
      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());
      expect(onComplete.mock.calls[0][0].project.slug).toBe(existingProject.slug);
    });

    it('blocks submit until the persisted notification selection is restored', async () => {
      const existingProject = ProjectFixture({slug: 'my-project', platform: 'python'});
      ProjectsStore.loadInitialData([existingProject]);

      const persistedSelection = {
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      };

      const createMock = MockApiClient.addMockResponse({
        url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        method: 'POST',
        body: existingProject,
      });

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        createdProjectSlug: existingProject.slug,
        selectedPlatform: pythonPlatform,
        onComplete,
      });

      // Before the messaging query resolves, the restore is pending: isReady
      // must be false so a premature click can't create a duplicate.
      expect(result.current.isReady).toBe(false);

      act(() => {
        result.current.form.handleSubmit();
      });

      // The submit bailed — no create POST, no completion.
      expect(createMock).not.toHaveBeenCalled();
      expect(onComplete).not.toHaveBeenCalled();

      // Once integrations load the restore settles: isReady becomes true.
      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );
      expect(result.current.isReady).toBe(true);

      // Now submit reuses the existing project without a new create.
      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());
      expect(createMock).not.toHaveBeenCalled();
      expect(onComplete.mock.calls[0][0].project.slug).toBe(existingProject.slug);
    });

    it('keeps submit enabled after unchecking integration once restore settles', async () => {
      const existingProject = ProjectFixture({slug: 'my-project', platform: 'python'});
      ProjectsStore.loadInitialData([existingProject]);

      const persistedSelection = {
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      };

      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        createdProjectSlug: existingProject.slug,
        selectedPlatform: pythonPlatform,
      });

      // Restore settles: the gate opens.
      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );
      expect(result.current.isReady).toBe(true);

      // Unchecking "notify via integration" drops INTEGRATION from actions.
      // The restore-complete latch must keep isReady true rather than wedging it.
      act(() => {
        result.current.form.setFieldValue('notifyViaIntegration', false);
      });
      expect(result.current.isReady).toBe(true);
    });

    it('unblocks submit when the messaging query fails permanently', async () => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        statusCode: 500,
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/`,
        body: organization,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/`,
        body: [],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/teams/`,
        body: [],
      });

      const persistedSelection = {
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      };

      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        selectedPlatform: pythonPlatform,
      });

      // Gate starts blocked while the query is in flight.
      expect(result.current.isReady).toBe(false);
      // After the query errors, the gate must release — the init effect never runs on
      // error so notificationPickerSettled stays false, but queryError is a standalone
      // escape hatch that bypasses that check.
      await waitFor(() => expect(result.current.isReady).toBe(true));
    });

    it('unblocks submit and falls back to email-only when saved integration is deleted', async () => {
      // The saved selection points to integrationId '999', which is not in the
      // current integration list (only slackIntegration with id '10' is
      // present). This simulates the integration being deleted after the form
      // was first submitted.
      const persistedSelection = {
        provider: 'slack',
        integrationId: '999',
        channel: '#eng',
      };

      const createdProject = ProjectFixture({slug: 'my-project', platform: 'python'});
      const createMock = MockApiClient.addMockResponse({
        url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        method: 'POST',
        body: createdProject,
      });

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        selectedPlatform: pythonPlatform,
        onComplete,
      });

      // Gate starts blocked while query is in flight.
      expect(result.current.isReady).toBe(false);

      // Once the query resolves and the picker shows the setup CTA (because the
      // saved integration is absent), the gate must release.
      await waitFor(() =>
        expect(result.current.notificationSeed.shouldRenderSetupButton).toBe(true)
      );
      expect(result.current.isReady).toBe(true);

      // Submitting falls back to email-only: no messaging rule is created and
      // onComplete receives notificationSelection === undefined.
      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());
      expect(createMock).toHaveBeenCalled();
      const {projectDetailsForm: submittedForm} = onComplete.mock.calls[0][0];
      expect(submittedForm.notificationSelection).toBeUndefined();
    });

    it('creates a new project when the notification channel changes on return', async () => {
      const existingProject = ProjectFixture({slug: 'my-project', platform: 'python'});
      ProjectsStore.loadInitialData([existingProject]);

      const persistedSelection = {
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: '#eng',
      };

      const createdProject = ProjectFixture({slug: 'my-project-v2', platform: 'python'});
      const createMock = MockApiClient.addMockResponse({
        url: `/teams/${organization.slug}/${adminTeam.slug}/projects/`,
        method: 'POST',
        body: createdProject,
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/detectors/`,
        body: [IssueStreamDetectorFixture({projectId: createdProject.id})],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/workflows/`,
        method: 'POST',
        body: AutomationFixture(),
      });

      const onComplete = jest.fn();
      const {result} = renderDetails({
        projectDetailsForm: {
          projectName: 'my-project',
          teamSlug: adminTeam.slug,
          alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
          notificationSelection: persistedSelection,
        },
        createdProjectSlug: existingProject.slug,
        selectedPlatform: pythonPlatform,
        onComplete,
      });

      await waitFor(() =>
        expect(result.current.form.state.values.provider).toBe('slack')
      );

      // User changes the channel, so the action differs from the saved one.
      act(() => {
        result.current.form.setFieldValue('channel', {
          label: '#different',
          value: '#different',
        });
      });

      act(() => {
        result.current.form.handleSubmit();
      });

      await waitFor(() => expect(onComplete).toHaveBeenCalled());
      expect(createMock).toHaveBeenCalled();
    });
  });
});
