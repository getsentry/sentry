import {useCallback, useState} from 'react';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import {
  type OAuthCallbackData,
  OAuthLoginStep,
} from 'sentry/components/pipeline/shared/oauthLoginStep';
import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

function PlanetScaleOAuthLoginStep({
  stepData,
  advance,
  isAdvancing,
}: PipelineStepProps<{oauthUrl?: string}, {code: string; state: string}>) {
  const [authorizationCanceled, setAuthorizationCanceled] = useState(false);
  const handleOAuthCallback = useCallback(
    ({code, state, rest}: OAuthCallbackData) => {
      if (rest.error) {
        setAuthorizationCanceled(true);
        return;
      }
      setAuthorizationCanceled(false);
      advance({code, state});
    },
    [advance]
  );

  return (
    <Stack gap="lg">
      {authorizationCanceled && (
        <Alert variant="warning" role="alert">
          {t(
            'PlanetScale authorization was canceled. Authorize your organization to try again.'
          )}
        </Alert>
      )}
      <OAuthLoginStep
        oauthUrl={stepData?.oauthUrl}
        isLoading={isAdvancing}
        serviceName="PlanetScale"
        onOAuthCallback={handleOAuthCallback}
        description={t(
          'Connect your PlanetScale organization so Seer can read query insights, branch metrics and schemas for its databases. Sentry requests read-only access. Select one organization when PlanetScale asks. The connection uses your PlanetScale access and stops working if you lose it. It is shared with your Sentry organization.'
        )}
      />
    </Stack>
  );
}

export const planetScaleIntegrationPipeline = {
  type: 'integration',
  provider: 'planetscale',
  actionTitle: t('Installing PlanetScale'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  steps: [
    {
      stepId: 'oauth_login',
      shortDescription: t('Authorizing PlanetScale'),
      component: PlanetScaleOAuthLoginStep,
    },
  ],
} as const satisfies PipelineDefinition;
