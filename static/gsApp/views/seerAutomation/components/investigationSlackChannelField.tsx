import {mutationOptions} from '@tanstack/react-query';
import {z} from 'zod';

import {FeatureBadge} from '@sentry/scraps/badge';
import {AutoSaveForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {useOrganization} from 'sentry/utils/useOrganization';

const schema = z.object({channelId: z.string()});

export function InvestigationSlackChannelField() {
  const organization = useOrganization();
  const canWrite = useCanWriteSettings();

  const saveChannel = mutationOptions({
    mutationFn: ({channelId}: z.infer<typeof schema>) =>
      fetchMutation<Organization>({
        method: 'PUT',
        url: getApiUrl('/organizations/$organizationIdOrSlug/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        data: {seerInvestigationSlackChannelId: channelId.trim() || null},
      }),
    onSuccess: updateOrganization,
  });

  return (
    <AutoSaveForm
      name="channelId"
      schema={schema}
      initialValue={organization.seerInvestigationSlackChannelId ?? ''}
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
            disabled={!canWrite}
          />
        </field.Layout.Row>
      )}
    </AutoSaveForm>
  );
}
