import {mutationOptions, useQuery} from '@tanstack/react-query';
import {z} from 'zod';

import {FeatureBadge} from '@sentry/scraps/badge';
import {AutoSaveForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {useOrganization} from 'sentry/utils/useOrganization';

const STAGING_SLACK = 'slack_staging';

const schema = z.object({channelId: z.string()});

export function InvestigationSlackChannelField() {
  const organization = useOrganization();
  const canWrite = useCanWriteSettings();
  const saved = organization.seerInvestigationSlackChannel ?? null;

  const {data: integrations, isPending: isLoadingWorkspaces} = useQuery(
    apiOptions.as<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {providerKey: STAGING_SLACK, includeConfig: 0},
        staleTime: 0,
      }
    )
  );
  const workspace = integrations?.find(integration => integration.status === 'active');

  const saveChannel = mutationOptions({
    mutationFn: ({channelId}: z.infer<typeof schema>) =>
      fetchMutation<Organization>({
        method: 'PUT',
        url: getApiUrl('/organizations/$organizationIdOrSlug/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        data: {
          seerInvestigationSlackChannel:
            channelId.trim() && workspace
              ? {integrationId: workspace.id, channelId: channelId.trim()}
              : null,
        },
      }),
    onSuccess: updateOrganization,
  });

  const disabled =
    !canWrite || isLoadingWorkspaces
      ? true
      : workspace
        ? false
        : t('Install the Slack (Staging) integration to choose a channel.');

  return (
    <AutoSaveForm
      name="channelId"
      schema={schema}
      initialValue={saved?.channelId ?? ''}
      mutationOptions={saveChannel}
    >
      {field => (
        <field.Layout.Row
          label={
            <Flex align="center" gap="sm">
              <Text>{t('Investigation Alerts Channel')}</Text>
              <FeatureBadge type="alpha" />
            </Flex>
          }
          hintText={t(
            'The ID of the Slack channel Seer posts in when an investigation needs your attention.'
          )}
        >
          <field.Input
            aria-label={t('Slack channel ID')}
            placeholder={t('Channel ID, like C0123456789')}
            value={field.state.value}
            onChange={field.handleChange}
            disabled={disabled}
          />
        </field.Layout.Row>
      )}
    </AutoSaveForm>
  );
}
