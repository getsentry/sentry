import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const planetScaleIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'planetscale',
  serviceName: 'PlanetScale',
  description: t(
    'Connect your PlanetScale organization so Seer can read query insights, branch metrics and schemas for its databases. Sentry requests read-only access. When PlanetScale asks, select the organizations Seer should read. The connection uses your PlanetScale access and stops working if you lose it. It is shared with your Sentry organization.'
  ),
  canceledMessage: t(
    'PlanetScale authorization was canceled. Authorize your organization to try again.'
  ),
  // A grant belongs to the user who approves it, so it breaks when that person leaves.
  acknowledgement: t(
    'I acknowledge that the recommended approach is to authorize with a PlanetScale service account, a PlanetScale user created for this connection, rather than my personal account.'
  ),
});
