import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  renderHookWithProviders,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import type {IntegrationChannel} from 'sentry/utils/integrations/messagingIntegrationTypes';

import {useMessagingChannel} from './useMessagingChannel';

const organization = OrganizationFixture();

const slackIntegration = OrganizationIntegrationsFixture({id: '10'});
const discordIntegration = OrganizationIntegrationsFixture({id: '20'});

function mockChannels(integrationId: string, results: Array<Record<string, string>>) {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/integrations/${integrationId}/channels/`,
    body: {results},
  });
}

type RenderChannelOpts = {
  channel?: IntegrationChannel | null;
  onChannelSelected?: jest.Mock;
  setChannel?: jest.Mock;
};

function renderChannel(
  provider: string,
  integration: typeof slackIntegration,
  {channel = null, setChannel = jest.fn(), onChannelSelected}: RenderChannelOpts = {}
) {
  return renderHookWithProviders(
    () =>
      useMessagingChannel({
        channel,
        integrationId: integration.id,
        provider,
        setChannel,
        onChannelSelected,
      }),
    {organization}
  );
}

describe('useMessagingChannel', () => {
  afterEach(() => {
    cleanup();
    MockApiClient.clearMockResponses();
  });

  describe('option shaping', () => {
    it('keys Slack options by display name', async () => {
      mockChannels('10', [
        {id: 'C123', name: 'general', display: '#general', type: 'channel'},
      ]);

      const {result} = renderChannel('slack', slackIntegration);

      await waitFor(() => expect(result.current.channelOptions).toBeDefined());
      expect(result.current.channelOptions).toEqual([
        {
          channelId: 'C123',
          channelName: '#general',
          label: '#general',
          value: '#general',
        },
      ]);
    });

    it('keys Discord options by id with display label', async () => {
      mockChannels('20', [
        {id: '1234567890', name: 'general', display: '#general', type: 'text'},
      ]);

      const {result} = renderChannel('discord', discordIntegration);

      await waitFor(() => expect(result.current.channelOptions).toBeDefined());
      expect(result.current.channelOptions).toEqual([
        {
          channelId: '1234567890',
          channelName: '#general',
          label: '#general (1234567890)',
          value: '1234567890',
        },
      ]);
    });
  });

  describe('label upgrade', () => {
    it('upgrades a restored id-as-label once the channel list loads', async () => {
      mockChannels('20', [{id: '2', name: 'alerts', display: '#alerts', type: 'text'}]);

      const mockSetChannel = jest.fn();
      renderChannel('discord', discordIntegration, {
        // Restored from persisted state: raw id used as placeholder label
        // until the channel list resolves it to a human-readable name.
        channel: {label: '2', value: '2'},
        setChannel: mockSetChannel,
      });

      await waitFor(() =>
        expect(mockSetChannel).toHaveBeenCalledWith({
          label: '#alerts (2)',
          value: '2',
          new: false,
          channelId: '2',
          channelName: '#alerts',
        })
      );
    });

    it('does not call setChannel when the label is already resolved', async () => {
      mockChannels('10', [
        {id: '1', name: 'general', display: '#general', type: 'channel'},
      ]);

      const mockSetChannel = jest.fn();
      const {result} = renderChannel('slack', slackIntegration, {
        channel: {
          channelId: '1',
          channelName: '#general',
          label: '#general',
          value: '#general',
          new: false,
        },
        setChannel: mockSetChannel,
      });

      await waitFor(() => expect(result.current.channelOptions).toBeDefined());
      expect(mockSetChannel).not.toHaveBeenCalled();
    });
  });

  describe('onChannelChange', () => {
    it('maps a listed value to its channel and a typed value to a new channel', async () => {
      mockChannels(slackIntegration.id, [
        {id: 'C123', name: 'general', display: '#general', type: 'channel'},
      ]);
      const setChannel = jest.fn();
      const onChannelSelected = jest.fn();
      const {result} = renderChannel('slack', slackIntegration, {
        setChannel,
        onChannelSelected,
      });
      await waitFor(() => expect(result.current.channelOptions).toBeDefined());

      act(() => result.current.onChannelChange('#general'));
      expect(setChannel).toHaveBeenLastCalledWith(
        expect.objectContaining({value: '#general', channelId: 'C123', new: false})
      );
      expect(onChannelSelected).toHaveBeenLastCalledWith('list');

      act(() => result.current.onChannelChange('#typed'));
      expect(setChannel).toHaveBeenLastCalledWith({
        value: '#typed',
        label: '#typed',
        new: true,
      });
      expect(onChannelSelected).toHaveBeenLastCalledWith('typed');

      act(() => result.current.onChannelChange(null));
      expect(setChannel).toHaveBeenLastCalledWith(null);
      expect(onChannelSelected).toHaveBeenCalledTimes(2);
    });
  });

  describe('background refetch resilience', () => {
    it('keeps channelOptions when a later channels refetch fails', async () => {
      const queryClient = makeTestQueryClient();
      mockChannels('10', [
        {id: 'C123', name: 'general', display: '#general', type: 'channel'},
      ]);

      const {result} = renderHookWithProviders(
        () =>
          useMessagingChannel({
            channel: null,
            integrationId: slackIntegration.id,
            provider: 'slack',
            setChannel: jest.fn(),
          }),
        {
          organization,
          additionalWrapper: ({children}) => (
            <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
          ),
        }
      );

      await waitFor(() => expect(result.current.channelOptions).toBeDefined());

      // Swap the endpoint for a 500 and trigger a background refetch.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/10/channels/`,
        statusCode: 500,
      });
      await act(async () => {
        await queryClient.invalidateQueries();
      });

      // A failed background refetch keeps the cached options.
      expect(result.current.channelOptions).toEqual([
        {
          channelId: 'C123',
          channelName: '#general',
          label: '#general',
          value: '#general',
        },
      ]);
    });
  });
});
