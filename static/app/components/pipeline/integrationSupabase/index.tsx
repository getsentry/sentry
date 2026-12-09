import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';
import {t} from 'sentry/locale';

export const supabaseIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'supabase',
  serviceName: 'Supabase',
  description: t(
    'Connect your Supabase organization so Seer can read project logs and current infrastructure and database metrics. Sentry requests read-only access, which a Supabase organization owner must authorize. This connection is shared with your Sentry organization.'
  ),
  canceledMessage: t(
    'Supabase authorization was canceled. Authorize your organization to try again.'
  ),
});
