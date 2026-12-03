import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {OrganizationIntegration} from 'sentry/types/integrations';

import {InvestigationSlackChannelField} from 'getsentry/views/seerAutomation/components/investigationSlackChannelField';

describe('InvestigationSlackChannelField', () => {
  const organization = OrganizationFixture({
    features: ['investigations-first-class-slack'],
    access: ['org:write'],
  });
  const workspace = OrganizationIntegrationsFixture({id: '15', name: 'Acme'});

  function mockWorkspaces(integrations: OrganizationIntegration[]) {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      match: [MockApiClient.matchQuery({providerKey: 'slack_staging'})],
      body: integrations,
    });
  }

  function mockSave() {
    return MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      method: 'PUT',
      body: organization,
    });
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('saves the channel ID as it was typed', async () => {
    mockWorkspaces([workspace]);
    const save = mockSave();

    render(<InvestigationSlackChannelField />, {organization});

    await waitFor(() =>
      expect(screen.getByRole('textbox', {name: 'Slack channel ID'})).toBeEnabled()
    );
    await userEvent.type(screen.getByRole('textbox', {name: 'Slack channel ID'}), 'C123');
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {seerInvestigationSlackChannel: {integrationId: '15', channelId: 'C123'}},
        })
      )
    );
  });

  it('shows the saved channel ID and clears it when emptied', async () => {
    mockWorkspaces([workspace]);
    const save = mockSave();

    render(<InvestigationSlackChannelField />, {
      organization: {
        ...organization,
        seerInvestigationSlackChannel: {integrationId: '15', channelId: 'C456'},
      },
    });

    const input = await screen.findByDisplayValue('C456');
    await waitFor(() => expect(input).toBeEnabled());
    await userEvent.clear(screen.getByRole('textbox', {name: 'Slack channel ID'}));
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({data: {seerInvestigationSlackChannel: null}})
      )
    );
  });

  it('saves to the first active staging workspace', async () => {
    mockWorkspaces([
      OrganizationIntegrationsFixture({id: '14', name: 'Old', status: 'disabled'}),
      workspace,
      OrganizationIntegrationsFixture({id: '16', name: 'Beta'}),
    ]);
    const save = mockSave();

    render(<InvestigationSlackChannelField />, {organization});

    await waitFor(() =>
      expect(screen.getByRole('textbox', {name: 'Slack channel ID'})).toBeEnabled()
    );
    await userEvent.type(screen.getByRole('textbox', {name: 'Slack channel ID'}), 'C789');
    await userEvent.tab();

    await waitFor(() =>
      expect(save).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {seerInvestigationSlackChannel: {integrationId: '15', channelId: 'C789'}},
        })
      )
    );
  });

  it('cannot type a channel without a staging Slack workspace', async () => {
    mockWorkspaces([]);

    render(<InvestigationSlackChannelField />, {organization});

    await userEvent.hover(await screen.findByRole('img', {name: 'Disabled'}));

    expect(
      await screen.findByText(
        'Install the Slack (Staging) integration to choose a channel.'
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Slack channel ID'})).toBeDisabled();
  });
});
