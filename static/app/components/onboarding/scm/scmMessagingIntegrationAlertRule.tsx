import {useQueryClient} from '@tanstack/react-query';

import {useStore, withForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getProviderDetails} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SCM_PROJECT_DETAILS_DEFAULT_VALUES} from './scmProjectDetailsForm';
import {useMessagingChannel} from './useMessagingChannel';
import {validateTypedChannel} from './validateTypedChannel';

/**
 * The provider, integration and channel pickers, laid out by the provider's
 * sentence. Each picker is its own row: the sentence renders into a flex
 * column, so each input and each run of text between them is a flex item, in
 * whatever order a translation puts the placeholders.
 */
export const ScmMessagingIntegrationAlertRule = withForm({
  defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  props: {} as {providersToIntegrations: Record<string, OrganizationIntegration[]>},
  render: function ScmMessagingIntegrationAlertRuleRender({
    form,
    providersToIntegrations,
  }) {
    const organization = useOrganization();
    const queryClient = useQueryClient();

    const provider = useStore(form.store, state => state.values.provider);
    const integrationId = useStore(form.store, state => state.values.integrationId);
    const channel = useStore(form.store, state => state.values.channel);

    const {channelOptions, isChannelLoading, onChannelChange} = useMessagingChannel({
      channel,
      integrationId,
      provider,
      setChannel: value => form.setFieldValue('channel', value),
      onChannelSelected: () =>
        trackAnalytics('project_creation.notify_channel_changed', {
          organization,
          variant: 'scm',
        }),
    });

    const details = getProviderDetails(provider);
    if (!provider || !details) {
      return null;
    }

    const providerKeys = Object.keys(providersToIntegrations);
    const integrations = providersToIntegrations[provider] ?? [];
    // Keep a typed channel selectable even though the list does not contain it.
    const channelSelectOptions =
      channel && !channelOptions?.some(option => option.value === channel.value)
        ? [channel, ...(channelOptions ?? [])]
        : (channelOptions ?? []);

    return (
      <Stack gap="md">
        {details.makeSentence({
          providerName: (
            <form.AppField name="provider">
              {field => (
                <field.Select
                  aria-label={t('provider')}
                  disabled={providerKeys.length === 1}
                  value={field.state.value}
                  options={providerKeys.map(key => ({
                    value: key,
                    label: getProviderDetails(key)?.name ?? key,
                  }))}
                  onChange={value => {
                    field.handleChange(value);
                    form.setFieldValue(
                      'integrationId',
                      providersToIntegrations[value]?.[0]?.id ?? null
                    );
                    form.setFieldValue('channel', null);
                    trackAnalytics('project_creation.notify_provider_changed', {
                      organization,
                      provider: value,
                      variant: 'scm',
                    });
                  }}
                />
              )}
            </form.AppField>
          ),
          integrationName: (
            <form.AppField name="integrationId">
              {field => (
                <field.Select
                  aria-label={t('integration')}
                  disabled={integrations.length === 1}
                  value={field.state.value}
                  options={integrations.map(i => ({value: i.id, label: i.name}))}
                  onChange={id => {
                    field.handleChange(id);
                    form.setFieldValue('channel', null);
                    trackAnalytics('project_creation.notify_integration_changed', {
                      organization,
                      variant: 'scm',
                    });
                  }}
                />
              )}
            </form.AppField>
          ),
          // The Slack API returns at most 1000 channels, so the channel select
          // stays creatable to let users enter one that is not in the results.
          target: (
            <form.AppField
              name="channel"
              validators={{
                onChangeAsync: ({value}) =>
                  validateTypedChannel({
                    queryClient,
                    organizationSlug: organization.slug,
                    integrationId,
                    channel: value,
                  }),
              }}
            >
              {field => (
                <field.Select
                  aria-label={t('channel')}
                  placeholder={details.placeholder}
                  searchable
                  clearable
                  creatable
                  options={channelSelectOptions}
                  isLoading={isChannelLoading || field.state.meta.isValidating}
                  disabled={!integrationId}
                  value={channel?.value ?? null}
                  onChange={onChannelChange}
                  formatCreateLabel={(inputValue: string) => inputValue}
                  showCreateOptionIcon={false}
                />
              )}
            </form.AppField>
          ),
        })}
      </Stack>
    );
  },
});
