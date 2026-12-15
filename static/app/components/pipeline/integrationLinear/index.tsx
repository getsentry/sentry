import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const linearIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'linear',
  serviceName: 'Linear',
  description: t(
    'Connect your Linear workspace so Seer can work with issues, projects, and comments for everyone in your organization. Sentry requests read and write access, which a Linear workspace admin must approve.'
  ),
  canceledMessage: t(
    'Linear authorization was canceled. Authorize your workspace to try again.'
  ),
});
