import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import * as analytics from 'sentry/utils/analytics';
import type {IntegrationChannel} from 'sentry/utils/integrations/messagingIntegrationTypes';

import {ScmMessagingIntegrationAlertRule} from './scmMessagingIntegrationAlertRule';
import {
  SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  type ScmProjectDetailsValues,
} from './scmProjectDetailsForm';

const organization = OrganizationFixture();
const slackA = OrganizationIntegrationsFixture({id: '1', name: "Moo Deng's Workspace"});
const slackB = OrganizationIntegrationsFixture({id: '2', name: "Moo Waan's Workspace"});
const discord = OrganizationIntegrationsFixture({id: '3', name: "Moo Deng's Server"});

function Rule({channel = null}: {channel?: IntegrationChannel | null}) {
  const defaultValues: ScmProjectDetailsValues = {
    ...SCM_PROJECT_DETAILS_DEFAULT_VALUES,
    notifyViaIntegration: true,
    provider: 'slack',
    integrationId: slackA.id,
    channel,
  };
  const form = useScrapsForm({...defaultFormOptions, defaultValues});
  return (
    <form.AppForm form={form}>
      <ScmMessagingIntegrationAlertRule
        providersToIntegrations={{slack: [slackA, slackB], discord: [discord]}}
      />
    </form.AppForm>
  );
}

describe('ScmMessagingIntegrationAlertRule', () => {
  beforeEach(() => {
    for (const integration of [slackA, slackB, discord]) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/${integration.id}/channels/`,
        body: {results: [{id: 'C1', name: 'general', display: '#general', type: 'text'}]},
      });
    }
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.restoreAllMocks();
  });

  it('renders the reused provider sentence with its three controls', () => {
    render(<Rule />, {organization});

    expect(screen.getByLabelText('provider')).toBeInTheDocument();
    expect(screen.getByLabelText('integration')).toBeInTheDocument();
    expect(screen.getByLabelText('channel')).toBeInTheDocument();

    // The provider sentence text is reused verbatim. The fragments are the
    // column's direct text nodes, so they read as one normalized string
    // ("Send [provider] notification to the [integration] workspace to [channel]").
    expect(screen.getByText('Send notification to the workspace to')).toBeInTheDocument();
  });

  it('shows the validation error for a typed channel that does not exist', async () => {
    const validateRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/${slackA.id}/channel-validate/`,
      body: {valid: false, detail: 'Channel not found'},
    });
    render(<Rule />, {organization});

    await userEvent.type(screen.getByLabelText('channel'), '#missing{Enter}');

    expect(await screen.findByText('Channel not found')).toBeInTheDocument();
    expect(validateRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({query: {channel: '#missing'}})
    );
    expect(screen.getByLabelText('channel')).toHaveAttribute('aria-invalid', 'true');
  });

  it('does not validate a channel picked from the list', async () => {
    const validateRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/${slackA.id}/channel-validate/`,
      body: {valid: true},
    });
    render(<Rule />, {organization});

    await selectEvent.select(screen.getByLabelText('channel'), '#general');

    expect(validateRequest).not.toHaveBeenCalled();
  });

  it('clears the channel when the integration changes', async () => {
    render(<Rule channel={{label: '#general', value: '#general'}} />, {organization});
    expect(await screen.findByText('#general')).toBeInTheDocument();

    await selectEvent.select(screen.getByLabelText('integration'), slackB.name);

    expect(screen.queryByText('#general')).not.toBeInTheDocument();
  });

  it('fires notify_*_changed with the scm variant in project creation', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    render(<Rule />, {organization});

    await selectEvent.select(screen.getByLabelText('channel'), '#general');
    await selectEvent.select(screen.getByLabelText('integration'), slackB.name);
    await selectEvent.select(screen.getByLabelText('provider'), 'Discord');

    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.notify_channel_changed',
      expect.objectContaining({variant: 'scm'})
    );
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.notify_integration_changed',
      expect.objectContaining({variant: 'scm'})
    );
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'project_creation.notify_provider_changed',
      expect.objectContaining({provider: 'discord', variant: 'scm'})
    );
  });
});
