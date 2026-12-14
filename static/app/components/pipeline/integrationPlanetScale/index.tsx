import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const planetScaleIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'planetscale',
  serviceName: 'PlanetScale',
  description: (
    <Stack gap="md">
      <Text>
        {t(
          'Connect a PlanetScale organization so Seer can read query insights, branch metrics and schemas for its databases. Sentry gets read-only access. You do not need to set anything up in PlanetScale first.'
        )}
      </Text>
      <List symbol="colored-numeric">
        <ListItem>
          {t(
            'Click Authorize PlanetScale and sign in with a PlanetScale account that can access the organization.'
          )}
        </ListItem>
        <ListItem>
          {t('When PlanetScale lists your organizations, select only that organization.')}
        </ListItem>
        <ListItem>
          {t(
            'Allow access. The connection uses your PlanetScale access, so it stops working if you lose it. Everyone in your Sentry organization shares it.'
          )}
        </ListItem>
      </List>
    </Stack>
  ),
  canceledMessage: t(
    'PlanetScale authorization was canceled. Authorize your organization to try again.'
  ),
});
