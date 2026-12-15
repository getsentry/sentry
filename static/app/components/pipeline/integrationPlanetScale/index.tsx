import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const planetScaleIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'planetscale',
  serviceName: 'PlanetScale',
  description: t(
    'Connect your PlanetScale organization so Seer can read query insights, branch metrics and schemas for its databases. Sentry requests read-only access. Select one organization when PlanetScale asks. The connection uses your PlanetScale access and stops working if you lose it. It is shared with your Sentry organization.'
  ),
  canceledMessage: t(
    'PlanetScale authorization was canceled. Authorize your organization to try again.'
  ),
});
