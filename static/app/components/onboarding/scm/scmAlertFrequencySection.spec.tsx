import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
} from 'sentry-test/reactTestingLibrary';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import {MessagingIntegrationAnalyticsView} from 'sentry/components/messagingIntegrations/setupMessagingIntegrationButton';
import * as analytics from 'sentry/utils/analytics';
import * as integrationUtil from 'sentry/utils/integrationUtil';
import {
  DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
  RuleAction,
} from 'sentry/views/projectInstall/issueAlertOptions';

import {ScmAlertFrequencySection} from './scmAlertFrequencySection';
import {
  SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  type ScmProjectDetailsValues,
} from './scmProjectDetailsForm';
import type {ScmNotificationSeed} from './useScmNotificationSeed';

const organization = OrganizationFixture();

const notificationSeed: ScmNotificationSeed = {
  providersToIntegrations: {},
  querySuccess: true,
  shouldRenderSetupButton: false,
  isSelectionSettled: true,
};

function Section({
  seed = notificationSeed,
  values,
}: {
  seed?: ScmNotificationSeed;
  values?: Partial<ScmProjectDetailsValues>;
}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {...SCM_PROJECT_DETAILS_DEFAULT_VALUES, ...values},
  });
  return (
    <form.AppForm form={form}>
      <ScmAlertFrequencySection notificationSeed={seed} />
    </form.AppForm>
  );
}

describe('ScmAlertFrequencySection', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.restoreAllMocks();
  });
  it('starts collapsed behind the Alert frequency toggle', async () => {
    render(<Section />, {organization});

    const toggle = screen.getByRole('button', {name: 'Alert frequency'});
    expect(
      screen.queryByRole('radiogroup', {name: 'Alert frequency'})
    ).not.toBeInTheDocument();

    await userEvent.click(toggle);
    expect(screen.getByRole('radiogroup', {name: 'Alert frequency'})).toBeInTheDocument();
  });

  it('shows the notification options when alerts are enabled', async () => {
    render(<Section />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));

    expect(screen.getByRole('group', {name: 'Notify via'})).toBeInTheDocument();
    expect(
      screen.getByText('Integration (Slack, Discord, MS Teams, etc.)')
    ).toBeInTheDocument();
  });

  it('shows the messaging rule when the Integration checkbox is clicked', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    const slack = OrganizationIntegrationsFixture({
      id: '1',
      name: 'Acme Slack',
      provider: {
        ...OrganizationIntegrationsFixture().provider,
        key: 'slack',
        slug: 'slack',
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/1/channels/`,
      body: {results: []},
    });
    render(
      <Section
        seed={{...notificationSeed, providersToIntegrations: {slack: [slack]}}}
        values={{provider: 'slack', integrationId: '1'}}
      />,
      {organization}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));

    expect(screen.queryByLabelText('channel')).not.toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('checkbox', {name: 'Integration (Slack, Discord, MS Teams, etc.)'})
    );

    expect(await screen.findByLabelText('channel')).toBeInTheDocument();
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.notify_integration_toggled',
      expect.objectContaining({enabled: true, variant: 'scm'})
    );
  });

  it('disables the Integration checkbox when the plan lacks alert-rule integrations', async () => {
    jest
      .spyOn(integrationUtil, 'getIntegrationFeatureGate')
      .mockReturnValue({
        IntegrationFeatures: p =>
          p.children({
            disabled: true,
            disabledReason: 'Requires Team Plan or above',
            ungatedFeatures: [],
            gatedFeatureGroups: [],
          }),
        FeatureList: () => null,
      });
    render(<Section />, {organization});
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));

    const checkbox = screen.getByRole('checkbox', {
      name: 'Integration (Slack, Discord, MS Teams, etc.)',
    });
    expect(checkbox).toBeDisabled();
    await userEvent.hover(checkbox.parentElement!);
    expect(await screen.findByText('Requires Team Plan or above')).toBeInTheDocument();
  });

  it('attributes SCM messaging installs to project creation', async () => {
    for (const providerKey of ['slack', 'discord', 'msteams']) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/config/integrations/`,
        body: {providers: [GitHubIntegrationProviderFixture({key: providerKey})]},
        match: [MockApiClient.matchQuery({provider_key: providerKey})],
      });
    }
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/pipeline/integration_pipeline/`,
      method: 'POST',
      body: {},
    });
    const trackIntegrationSpy = jest.spyOn(analytics, 'trackAnalytics');

    renderGlobalModal();
    render(<Section seed={{...notificationSeed, shouldRenderSetupButton: true}} />, {
      organization,
    });
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await userEvent.click(
      await screen.findByRole('button', {name: /connect to messaging/i})
    );
    const addButtons = await screen.findAllByRole('button', {name: /add integration/i});
    await userEvent.click(addButtons[0]!);

    expect(trackIntegrationSpy).toHaveBeenCalledWith(
      'integrations.installation_start',
      expect.objectContaining({
        view: MessagingIntegrationAnalyticsView.PROJECT_CREATION,
        variant: 'scm',
      })
    );
  });

  it('tracks alert setting and threshold edits', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    render(<Section />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));
    await userEvent.click(screen.getByRole('radio', {name: 'Custom threshold'}));
    await userEvent.type(screen.getByRole('spinbutton', {name: 'Alert threshold'}), '5');

    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.project_details_alert_selected',
      expect.objectContaining({option: 'custom', variant: 'scm'})
    );
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.alert_threshold_edited',
      expect.objectContaining({field: 'threshold', variant: 'scm'})
    );
    expect(screen.getByRole('spinbutton', {name: 'Alert threshold'})).toHaveValue(105);
  });

  it('hides the notification options when alerts are turned off', async () => {
    render(
      <Section
        values={{
          alertRuleConfig: {
            ...DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
            alertSetting: RuleAction.CREATE_ALERT_LATER,
          },
        }}
      />,
      {organization}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Alert frequency'}));

    expect(screen.getByRole('radiogroup', {name: 'Alert frequency'})).toBeInTheDocument();
    expect(screen.queryByText('Notify via')).not.toBeInTheDocument();
  });
});
