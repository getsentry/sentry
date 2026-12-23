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
  MultipleCheckboxOptions,
} from 'sentry/utils/integrations/messagingIntegrationTypes';

import {useScmNotificationAction} from './issueAlertNotificationOptions';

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

describe('useScmNotificationAction', () => {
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

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('auto-selects the first integration when no selection is given', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {result} = renderHookWithProviders(() => useScmNotificationAction(), {
      organization,
    });

    await waitFor(() => expect(result.current.notificationProps.provider).toBe('slack'));
    expect(result.current.notificationProps.integration?.id).toBe(slackIntegration.id);
    expect(result.current.notificationProps.actions).not.toContain(
      MultipleCheckboxOptions.INTEGRATION
    );
  });

  it('applies a selection directly, with no decoding, when the integration is already loaded', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {result} = renderHookWithProviders(
      () =>
        useScmNotificationAction({
          provider: 'slack',
          integrationId: slackIntegration.id,
          channel: '#eng',
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.notificationProps.provider).toBe('slack'));
    expect(result.current.notificationProps.integration?.id).toBe(slackIntegration.id);
    expect(result.current.notificationProps.channel?.value).toBe('#eng');
    expect(result.current.notificationProps.actions).toContain(
      MultipleCheckboxOptions.INTEGRATION
    );
    expect(result.current.notificationProps.shouldRenderSetupButton).toBe(false);
  });

  it('picks the selected integration over the first in the list', async () => {
    const secondSlack = OrganizationIntegrationsFixture({
      id: '2',
      name: 'second-workspace',
      status: 'active',
      provider: slackIntegration.provider,
    });
    addIntegrationsResponse([slackIntegration, secondSlack]);

    const {result} = renderHookWithProviders(
      () =>
        useScmNotificationAction({
          provider: 'slack',
          integrationId: secondSlack.id,
          channel: '#team',
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.notificationProps.provider).toBe('slack'));
    expect(result.current.notificationProps.integration?.id).toBe(secondSlack.id);
    expect(result.current.notificationProps.channel?.value).toBe('#team');
  });

  it('waits for a refetch when the selected integration is not loaded yet', async () => {
    // First fetch returns nothing (integration not yet visible / mid-load).
    addIntegrationsResponse([]);

    const {result} = renderHookWithProviders(
      () =>
        useScmNotificationAction({
          provider: 'slack',
          integrationId: slackIntegration.id,
          channel: '#eng',
        }),
      {organization}
    );

    // Query resolved but integration list empty: setup CTA shown, guard not
    // latched, INTEGRATION must NOT be in actions (picker not half-applied).
    await waitFor(() =>
      expect(result.current.notificationProps.shouldRenderSetupButton).toBe(true)
    );
    expect(result.current.notificationProps.querySuccess).toBe(true);
    expect(result.current.notificationProps.provider).toBeUndefined();
    expect(result.current.notificationProps.actions).not.toContain(
      MultipleCheckboxOptions.INTEGRATION
    );

    // Refetch delivers the Slack integration.
    MockApiClient.clearMockResponses();
    addIntegrationsResponse([slackIntegration]);
    act(() => {
      focusManager.setFocused(false);
    });
    act(() => {
      focusManager.setFocused(true);
    });

    // Full restore completes: provider, integration, channel, and actions are set.
    await waitFor(() => expect(result.current.notificationProps.provider).toBe('slack'));
    expect(result.current.notificationProps.integration?.id).toBe(slackIntegration.id);
    expect(result.current.notificationProps.channel?.value).toBe('#eng');
    expect(result.current.notificationProps.actions).toContain(
      MultipleCheckboxOptions.INTEGRATION
    );
    expect(result.current.notificationProps.shouldRenderSetupButton).toBe(false);
  });

  it('shows the setup CTA without latching when there are no integrations at all', async () => {
    addIntegrationsResponse([]);

    const {result} = renderHookWithProviders(
      () =>
        useScmNotificationAction({
          provider: 'slack',
          integrationId: slackIntegration.id,
          channel: '#eng',
        }),
      {organization}
    );

    await waitFor(() =>
      expect(result.current.notificationProps.shouldRenderSetupButton).toBe(true)
    );
    expect(result.current.notificationProps.querySuccess).toBe(true);
    expect(result.current.notificationProps.actions).not.toContain(
      MultipleCheckboxOptions.INTEGRATION
    );
  });

  it('falls back to auto-select when no integrationId is given', async () => {
    addIntegrationsResponse([slackIntegration]);

    const {result} = renderHookWithProviders(
      () => useScmNotificationAction({provider: 'slack'}),
      {organization}
    );

    // No integrationId means the hook treats the input as no stored selection
    // and auto-selects the first available integration instead.
    await waitFor(() => expect(result.current.notificationProps.provider).toBe('slack'));
    expect(result.current.notificationProps.integration?.id).toBe(slackIntegration.id);
    expect(result.current.notificationProps.actions).not.toContain(
      MultipleCheckboxOptions.INTEGRATION
    );
  });
});

describe('buildNotificationSelection', () => {
  it('returns undefined when there is no provider or integration selected', () => {
    expect(
      buildNotificationSelection({
        provider: undefined,
        integration: undefined,
        channel: undefined,
      })
    ).toBeUndefined();
  });

  it('returns undefined when provider and integration are set but channel is absent', () => {
    const integration = OrganizationIntegrationsFixture({id: '5'});
    expect(
      buildNotificationSelection({provider: 'slack', integration, channel: undefined})
    ).toBeUndefined();
  });

  it('maps provider, integration id, and channel into a raw selection', () => {
    const integration = OrganizationIntegrationsFixture({id: '5'});
    expect(
      buildNotificationSelection({
        provider: 'slack',
        integration,
        channel: {label: '#eng', value: '#eng'},
      })
    ).toEqual({provider: 'slack', integrationId: '5', channel: '#eng'});
  });
});
