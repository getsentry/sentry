import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';

export const supabaseIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'supabase',
  serviceName: 'Supabase',
});
