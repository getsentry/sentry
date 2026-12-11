import {createOAuthIntegrationPipeline} from 'sentry/components/pipeline/shared/oauthIntegrationPipeline';

export const linearIntegrationPipeline = createOAuthIntegrationPipeline({
  provider: 'linear',
  serviceName: 'Linear',
});
