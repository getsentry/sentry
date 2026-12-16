import {useEffect} from 'react';
import {skipToken, useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {
  type ChannelIdentityField,
  getChannelSelectedBy,
  type IntegrationChannel,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useOrganization} from 'sentry/utils/useOrganization';

type Channel = {display: string; id: string; name: string; type: string};

type ChannelListResponse = {results: Channel[]};

/**
 * A picker entry for a raw channel, carrying both identifiers so a caller can
 * target whichever field the provider's backend resolves (`channelTargetedBy`).
 * Id-keyed providers show the id alongside the name, since the name alone
 * cannot tell two same-named channels apart.
 */
function toChannelOption(
  channel: Channel,
  channelSelectedBy: ChannelIdentityField
): IntegrationChannel {
  const keyedByName = channelSelectedBy === 'channelName';
  return {
    label: keyedByName ? channel.display : `${channel.display} (${channel.id})`,
    value: keyedByName ? channel.display : channel.id,
    channelId: channel.id,
    channelName: channel.display,
  };
}

type Input = {
  channel: IntegrationChannel | null;
  integrationId: string | null;
  provider: string | null;
  setChannel: (channel: IntegrationChannel | null) => void;
  /**
   * Called when a channel is chosen: `list` for a pick from the loaded
   * channel list, `typed` for a name the user entered. Clearing the field
   * does not call it. Callers own the analytics event they fire from it.
   */
  onChannelSelected?: (source: 'list' | 'typed') => void;
};

/**
 * Owns the channel-loading half of messaging alert rules:
 *   - /channels/ query (skipped without provider + integration)
 *   - channelOptions shaping (Slack and MS Teams keyed by display name; Discord
 *     keyed by id with `display (id)` labels, since the name alone cannot
 *     disambiguate same-named channels)
 *   - Label-upgrade effect: restores raw-id labels to human-readable once the
 *     channel list loads; never touches user-created (channel.new) entries
 *   - onChannelChange, which maps a picked or typed select value to a channel
 *
 * Validating a typed channel is the form field's job, see
 * `validateTypedChannel`.
 */
export function useMessagingChannel({
  channel,
  integrationId,
  provider,
  setChannel,
  onChannelSelected,
}: Input) {
  const organization = useOrganization();

  const {data: channels, isPending} = useQuery({
    ...apiOptions.as<ChannelListResponse>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {
        path:
          provider && integrationId
            ? {organizationIdOrSlug: organization.slug, integrationId}
            : skipToken,
        staleTime: Infinity,
      }
    ),
    refetchOnWindowFocus: false,
  });

  const channelSelectedBy = getChannelSelectedBy(provider);
  const channelOptions = channels?.results.map(ch =>
    toChannelOption(ch, channelSelectedBy)
  );

  useEffect(() => {
    // A restored channel (e.g. from persisted/default actions) only has a raw
    // id as its label until the channel list loads. Upgrade it to the
    // human-readable label, and both identifiers, once we can resolve it.
    // Skips user-created channels, which intentionally keep their typed-in
    // label.
    if (!channel || channel.new) {
      return;
    }
    const match = channelOptions?.find(option => option.value === channel.value);
    if (
      match &&
      (match.label !== channel.label || match.channelId !== channel.channelId)
    ) {
      setChannel({...match, new: false});
    }
  }, [channel, channelOptions, setChannel]);

  return {
    channelOptions,
    isChannelLoading: isPending,
    /** Takes the select's raw value: a listed channel's key or a typed name. */
    onChannelChange: (value: string | null) => {
      if (!value) {
        setChannel(null);
        return;
      }
      const listed = channelOptions?.find(option => option.value === value);
      if (listed) {
        setChannel({...listed, new: false});
        onChannelSelected?.('list');
        return;
      }
      setChannel({value, label: value, new: true});
      onChannelSelected?.('typed');
    },
  };
}
