import {useMemo} from 'react';
import styled from '@emotion/styled';

import {Select, type SelectValue} from '@sentry/scraps/select';

import {FieldGroup} from 'sentry/components/forms/fieldGroup';
import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  providerDetails,
  type IntegrationChannel,
  type IssueAlertNotificationProps,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useMessagingChannel} from './useMessagingChannel';

/**
 * Shared data + handlers for the messaging-integration alert rule. Owns the
 * provider/integration option lists and change handlers; delegates channel
 * loading, validation, and option shaping to `useMessagingChannel`.
 */
export function useMessagingIntegrationAlertRule(
  {
    channel,
    integration,
    provider,
    setChannel,
    setIntegration,
    setProvider,
    providersToIntegrations,
  }: IssueAlertNotificationProps,
  // For project creation, `variant` identifies the SCM or legacy experience.
  // Other flows leave it undefined and do not emit these change events.
  variant?: 'scm' | 'legacy'
) {
  const organization = useOrganization();

  const {
    channelOptions,
    isChannelLoading,
    isChannelsError,
    channelsData,
    channelError,
    clearChannelValidation,
    onChannelChange,
    onCreateChannel,
  } = useMessagingChannel({
    channel,
    integration,
    provider,
    setChannel,
    onChannelSelected: variant
      ? () =>
          trackAnalytics('project_creation.notify_channel_changed', {
            organization,
            variant,
          })
      : undefined,
  });

  const providerOptions = useMemo(
    () =>
      Object.keys(providersToIntegrations).map(p => ({
        value: p,
        label: providerDetails[p as keyof typeof providerDetails].name,
      })),
    [providersToIntegrations]
  );
  const integrationOptions = useMemo(
    () =>
      provider && providersToIntegrations[provider]
        ? providersToIntegrations[provider]?.map(i => ({value: i, label: i.name}))
        : [],
    [providersToIntegrations, provider]
  );

  return {
    provider,
    integration,
    channel,
    providerOptions,
    integrationOptions,
    channelOptions,
    isChannelLoading,
    isChannelsError,
    channelsData,
    channelError,
    providerDisabled: Object.keys(providersToIntegrations).length === 1,
    integrationDisabled: integrationOptions.length === 1,
    onProviderChange: (option: SelectValue<string>) => {
      setProvider(option.value);
      setIntegration(providersToIntegrations[option.value]![0]);
      setChannel(undefined);
      clearChannelValidation();
      if (variant) {
        trackAnalytics('project_creation.notify_provider_changed', {
          organization,
          provider: option.value,
          variant,
        });
      }
    },
    onIntegrationChange: (option: SelectValue<OrganizationIntegration>) => {
      setIntegration(option.value);
      setChannel(undefined);
      clearChannelValidation();
      if (variant) {
        trackAnalytics('project_creation.notify_integration_changed', {
          organization,
          variant,
        });
      }
    },
    onChannelChange,
    onCreateChannel,
  };
}

type ChannelSelectProps = {
  disabled: boolean;
  isLoading: boolean;
  onChange: (option: IntegrationChannel | null) => void;
  onCreateOption: (value: string) => void;
  options: IntegrationChannel[] | undefined;
  provider: string;
  value: IntegrationChannel | undefined;
  autoFocus?: boolean;
  className?: string;
  /** Lets a visible `label` reference the select through `htmlFor`. */
  inputId?: string;
};

/**
 * The creatable channel picker, shared by both layouts. The Slack API returns
 * at most 1000 channels, so it stays creatable to let users enter one that is
 * not in the results.
 *
 * @public Consumed by the SCM layout in a downstream PR.
 */
export function ChannelSelect({
  autoFocus,
  className,
  inputId,
  provider,
  options,
  value,
  isLoading,
  disabled,
  onChange,
  onCreateOption,
}: ChannelSelectProps) {
  const selectedOption = value ?? null;
  const optionsWithSelectedValue =
    selectedOption && !options?.some(option => option.value === selectedOption.value)
      ? [selectedOption, ...(options ?? [])]
      : options;

  return (
    <Select
      className={className}
      id={inputId}
      autoFocus={autoFocus}
      aria-label={t('channel')}
      placeholder={providerDetails[provider as keyof typeof providerDetails]?.placeholder}
      searchable
      options={optionsWithSelectedValue ?? []}
      loading={isLoading}
      disabled={disabled}
      value={value?.value ?? null}
      onChange={option =>
        onChange(optionsWithSelectedValue?.find(channel => channel === option) ?? null)
      }
      onCreateOption={onCreateOption}
      blurInputOnSelect={false}
      clearable
      creatable
      formatCreateLabel={(inputValue: string) => inputValue}
      showCreateOptionIcon={false}
    />
  );
}

/** @public Consumed by the SCM layout in a downstream PR. */
export const ChannelField = styled(FieldGroup)`
  padding: 0;
`;
