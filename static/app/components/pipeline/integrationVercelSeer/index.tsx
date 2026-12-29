import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const vercelSeerIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'vercelseer',
  serviceName: 'Vercel',
  description: t(
    "Connect your Vercel team so Seer can read its projects, deployments, build and runtime logs, metrics and feature flags. Logs can contain your customers' data. Sentry requests read-only access. Select one team when Vercel asks. The connection uses your Vercel access and may stop working if you lose it. It is shared with your Sentry organization."
  ),
  canceledMessage: t(
    'Vercel authorization was canceled. Authorize your team to try again.'
  ),
  // A grant belongs to the user who approves it, so it can break when that person leaves.
  acknowledgement: t(
    'I acknowledge that the recommended approach is to authorize with a Vercel user created for this connection, rather than my personal account.'
  ),
});
