import {useCallback, useState} from 'react';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

import {type OAuthCallbackData, OAuthLoginStep} from './oauthLoginStep';

interface OAuthIntegrationPipelineOptions<P extends string> {
  provider: P;
  serviceName: string;
}

interface OAuthIntegrationStepData {
  /** Shown when the provider redirects back with an error, such as access_denied. */
  canceledMessage?: string;
  description?: string;
  oauthUrl?: string;
}

/**
 * Builds a pipeline whose only step is an OAuth authorization popup. The
 * backend sends the step's copy with the authorization URL, so adding a
 * provider needs no frontend copy. A provider that redirects back with an
 * error returns no code, so the step shows the cancellation message and lets
 * the user try again instead of submitting an empty code.
 */
export function createOAuthIntegrationPipeline<const P extends string>({
  provider,
  serviceName,
}: OAuthIntegrationPipelineOptions<P>) {
  function OAuthIntegrationLoginStep({
    stepData,
    advance,
    isAdvancing,
  }: PipelineStepProps<OAuthIntegrationStepData, {code: string; state: string}>) {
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
            {stepData?.canceledMessage ??
              t('%s authorization was canceled.', serviceName)}
          </Alert>
        )}
        <OAuthLoginStep
          oauthUrl={stepData?.oauthUrl}
          isLoading={isAdvancing}
          serviceName={serviceName}
          onOAuthCallback={handleOAuthCallback}
          // The step renders before the backend responds. Showing nothing until
          // then avoids flashing the generic copy, which remains the fallback
          // for a backend that sends no description.
          description={stepData?.description ?? (stepData?.oauthUrl ? undefined : '')}
        />
      </Stack>
    );
  }

  return {
    type: 'integration',
    provider,
    actionTitle: t('Installing %s', serviceName),
    getCompletionData: pipelineComplete<IntegrationWithConfig>,
    completionView: null,
    steps: [
      {
        stepId: 'oauth_login',
        shortDescription: t('Authorizing %s', serviceName),
        component: OAuthIntegrationLoginStep,
      },
    ],
  } as const satisfies PipelineDefinition<'integration', P>;
}
