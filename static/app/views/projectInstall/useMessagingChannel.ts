import {useEffect, useMemo} from 'react';
import {skipToken, useQuery, useQueryClient} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {
  type ChannelIdentityField,
  getChannelSelectedBy,
  type IntegrationChannel,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useOrganization} from 'sentry/utils/useOrganization';

import {validateChannelQueryOptions} from './useValidateChannel';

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
  channel: IntegrationChannel | undefined;
  integration: OrganizationIntegration | undefined;
  provider: string | undefined;
  setChannel: (channel?: IntegrationChannel) => void;
  /**
   * Called when a channel is chosen: `list` for a pick from the loaded
   * channel list, `typed` for a name the user entered. Clearing the field
   * does not call it. Callers own the analytics event they fire from it.
   */
  onChannelSelected?: (source: 'list' | 'typed') => void;
  options?: {refetchOnWindowFocus?: boolean};
};

export type UseMessagingChannelResult = {
  channelError: string | undefined;
  channelOptions: IntegrationChannel[] | undefined;
  channelsData: ChannelListResponse | undefined;
  /**
   * Removes the cached validate-channel query for the current selection.
   * Call when the integration or provider changes so stale errors are cleared.
   */
  clearChannelValidation: () => void;
  isChannelLoading: boolean;
  isChannelsError: boolean;
  onChannelChange: (option: IntegrationChannel | null) => void;
  onCreateChannel: (newOption: string) => void;
};

/**
 * Owns the channel-loading half of messaging alert rules:
 *   - /channels/ query (skipped without provider + integration; staleTime
 *     Infinity unless refetchOnWindowFocus is set)
 *   - /channel-validate/ for manually entered channels
 *   - channelOptions shaping (Slack and MS Teams keyed by display name; Discord
 *     keyed by id with `display (id)` labels, since the name alone cannot
 *     disambiguate same-named channels)
 *   - Label-upgrade effect: restores raw-id labels to human-readable once the
 *     channel list loads; never touches user-created (channel.new) entries
 *   - onChannelChange / onCreateChannel with an optional onChannelSelected hook
 *
 */
export function useMessagingChannel({
  channel,
  integration,
  provider,
  setChannel,
  onChannelSelected,
  options,
}: Input): UseMessagingChannelResult {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const refetchOnWindowFocus = options?.refetchOnWindowFocus ?? false;

  const {
    data: channels,
    isPending,
    isLoadingError: isChannelsError,
  } = useQuery({
    ...apiOptions.as<ChannelListResponse>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {
        path:
          provider && integration?.id
            ? {organizationIdOrSlug: organization.slug, integrationId: integration.id}
            : skipToken,
        staleTime: refetchOnWindowFocus ? 0 : Infinity,
      }
    ),
    refetchOnWindowFocus,
  });

  const validateChannelOptions = validateChannelQueryOptions({
    organizationSlug: organization.slug,
    channel,
    integrationId: integration?.id,
  });
  const validateChannel = useQuery({
    ...validateChannelOptions,
    enabled: !!integration?.id && !!channel?.new,
    refetchOnWindowFocus,
  });
  const channelError =
    validateChannel.data?.valid === false
      ? (validateChannel.data.detail ??
        t(
          "We can't find this channel, or Sentry doesn't have access to it. Check the name, or choose a different channel."
        ))
      : validateChannel.isLoadingError
        ? t("We couldn't check this channel. Make sure the name is right.")
        : undefined;
  const clearChannelValidation = () =>
    queryClient.removeQueries({queryKey: validateChannelOptions.queryKey});

  const channelSelectedBy = getChannelSelectedBy(provider);
  const channelOptions = useMemo(
    () => channels?.results.map(ch => toChannelOption(ch, channelSelectedBy)),
    [channels, channelSelectedBy]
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
    isChannelLoading: isPending || validateChannel.isFetching,
    // The channels endpoint returns HTTP 200 with an empty results list when the
    // upstream provider API fails, so isChannelsError only catches network or auth
    // failures. An empty channelOptions list may still indicate an unreachable
    // provider rather than a genuinely empty workspace.
    isChannelsError,
    channelsData: channels,
    channelError,
    clearChannelValidation,
    onChannelChange: (option: IntegrationChannel | null) => {
      // The picker also lists the typed channel, so picking it again must leave
      // it marked as typed: only then is it validated.
      setChannel(option ? {...option, new: option.new ?? false} : undefined);
      clearChannelValidation();
      if (option) {
        onChannelSelected?.('list');
      }
    },
    onCreateChannel: (newOption: string) => {
      setChannel({value: newOption, label: newOption, new: true});
      onChannelSelected?.('typed');
    },
  };
}
