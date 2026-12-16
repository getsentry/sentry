import {focusManager} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {IssueAlertActionType} from 'sentry/types/alerts';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {
  buildIntegrationAction,
  buildNotificationSelection,
  getChannelTarget,
  type NotificationSelection,
} from 'sentry/utils/integrations/messagingIntegrationTypes';

import {useScmNotificationSeed} from './useScmNotificationSeed';

describe('buildIntegrationAction', () => {
  it.each([
    [
      'slack',
      '#alerts',
      {id: IssueAlertActionType.SLACK, workspace: '15', channel: '#alerts'},
    ],
    [
      'discord',
      '123456789',
      {id: IssueAlertActionType.DISCORD, server: '15', channel_id: '123456789'},
    ],
    [
      'msteams',
      'General',
      {id: IssueAlertActionType.MS_TEAMS, team: '15', channel: 'General'},
    ],
  ])('serializes a %s destination', (provider, channel, expectedAction) => {
    expect(buildIntegrationAction({provider, integrationId: '15', channel})).toEqual(
      expectedAction
    );
  });

  it('returns undefined for an incomplete or unsupported selection', () => {
    expect(buildIntegrationAction({provider: 'slack'})).toBeUndefined();
    expect(
      buildIntegrationAction({
        provider: 'unsupported',
        integrationId: '15',
        channel: '#alerts',
      })
    ).toBeUndefined();
  });
});

describe('getChannelTarget', () => {
  it.each([
    [
      'slack',
      {label: '#alerts', value: '#alerts', channelId: 'C123', channelName: '#alerts'},
      '#alerts',
    ],
    [
      'discord',
      {
        label: '#alerts (123456789)',
        value: '123456789',
        channelId: '123456789',
        channelName: '#alerts',
      },
      '123456789',
    ],
    [
      'msteams',
      {
        label: 'General',
        value: 'General',
        channelId: '19:abc@thread.tacv2',
        channelName: 'General',
      },
      'General',
    ],
  ])('targets the field the %s backend resolves', (provider, channel, target) => {
    expect(getChannelTarget(provider, channel)).toBe(target);
  });

  it('falls back to the picker value for a typed channel', () => {
    expect(
      getChannelTarget('msteams', {label: 'General', value: 'General', new: true})
    ).toBe('General');
  });
});

describe('useScmNotificationSeed', () => {
  const organization = OrganizationFixture();

  const slackIntegration = OrganizationIntegrationsFixture({
    id: '1',
    name: 'my-workspace',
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

  function addIntegrationsResponse(body: OrganizationIntegration[]) {
    return MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body,
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
  }

  function renderSeed(saved?: NotificationSelection) {
    const onSeed = jest.fn();
    const hook = renderHookWithProviders(() => useScmNotificationSeed({saved, onSeed}), {
      organization,
    });
    return {...hook, onSeed};
  }

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('auto-selects the first integration without turning integration alerts on', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {result, onSeed} = renderSeed();

    // Without a saved selection there is nothing to wait for.
    expect(result.current.isSelectionSettled).toBe(true);
    await waitFor(() => expect(onSeed).toHaveBeenCalledTimes(1));
    expect(onSeed).toHaveBeenCalledWith({
      provider: 'slack',
      integrationId: slackIntegration.id,
      channel: null,
    });
  });

  it('restores a saved selection when its integration is loaded', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {result, onSeed} = renderSeed({
      provider: 'slack',
      integrationId: slackIntegration.id,
      channel: '#eng',
    });

    await waitFor(() => expect(result.current.isSelectionSettled).toBe(true));
    expect(onSeed).toHaveBeenCalledWith({
      provider: 'slack',
      integrationId: slackIntegration.id,
      channel: {label: '#eng', value: '#eng'},
      notifyViaIntegration: true,
    });
    expect(result.current.shouldRenderSetupButton).toBe(false);
  });

  it('picks the saved integration over the first in the list', async () => {
    const secondSlack = OrganizationIntegrationsFixture({
      id: '2',
      name: 'second-workspace',
      status: 'active',
      provider: slackIntegration.provider,
    });
    addIntegrationsResponse([slackIntegration, secondSlack]);

    const {onSeed} = renderSeed({
      provider: 'slack',
      integrationId: secondSlack.id,
      channel: '#team',
    });

    await waitFor(() =>
      expect(onSeed).toHaveBeenCalledWith(
        expect.objectContaining({integrationId: secondSlack.id})
      )
    );
  });

  it('waits for a refetch when the saved integration is not loaded yet', async () => {
    addIntegrationsResponse([]);

    const {result, onSeed} = renderSeed({
      provider: 'slack',
      integrationId: slackIntegration.id,
      channel: '#eng',
    });

    // Setup CTA shown and nothing half-applied while the integration is missing.
    await waitFor(() => expect(result.current.shouldRenderSetupButton).toBe(true));
    expect(result.current.querySuccess).toBe(true);
    expect(onSeed).not.toHaveBeenCalled();

    MockApiClient.clearMockResponses();
    addIntegrationsResponse([slackIntegration]);
    act(() => {
      focusManager.setFocused(false);
    });
    act(() => {
      focusManager.setFocused(true);
    });

    await waitFor(() =>
      expect(onSeed).toHaveBeenCalledWith(
        expect.objectContaining({
          integrationId: slackIntegration.id,
          notifyViaIntegration: true,
        })
      )
    );
    expect(result.current.shouldRenderSetupButton).toBe(false);
  });

  it('falls back to auto-select when no integrationId is saved', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {onSeed} = renderSeed({provider: 'slack', integrationId: '', channel: ''});

    await waitFor(() =>
      expect(onSeed).toHaveBeenCalledWith({
        provider: 'slack',
        integrationId: slackIntegration.id,
        channel: null,
      })
    );
  });
});

describe('buildNotificationSelection', () => {
  it('returns undefined when there is no provider or integration selected', () => {
    expect(
      buildNotificationSelection({provider: null, integrationId: null, channel: null})
    ).toBeUndefined();
  });

  it('returns undefined when provider and integration are set but channel is absent', () => {
    expect(
      buildNotificationSelection({provider: 'slack', integrationId: '5', channel: null})
    ).toBeUndefined();
  });

  it('maps provider, integration id, and channel into a raw selection', () => {
    expect(
      buildNotificationSelection({
        provider: 'slack',
        integrationId: '5',
        channel: {label: '#eng', value: '#eng'},
      })
    ).toEqual({provider: 'slack', integrationId: '5', channel: '#eng'});
  });
});
