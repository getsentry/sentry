import {useCallback, useState} from 'react';

import {Alert} from '@sentry/scraps/alert';
import {Checkbox} from '@sentry/scraps/checkbox';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

import {type OAuthCallbackData, OAuthLoginStep} from './oauthLoginStep';

interface OAuthIntegrationPipelineOptions<P extends string> {
  /** Shown when the provider redirects back with an error, such as access_denied. */
  canceledMessage: string;
  description: string;
  provider: P;
  serviceName: string;
  /** A statement the user must check before authorizing. */
  acknowledgement?: string;
}

/**
 * Builds a pipeline whose only step is an OAuth authorization popup. A
 * provider that redirects back with an error returns no code, so the step
 * shows `canceledMessage` and lets the user try again instead of submitting an
 * empty code.
 */
export function createOAuthIntegrationPipeline<const P extends string>({
  provider,
  serviceName,
  description,
  canceledMessage,
  acknowledgement,
}: OAuthIntegrationPipelineOptions<P>) {
  function OAuthIntegrationLoginStep({
    stepData,
    advance,
    isAdvancing,
  }: PipelineStepProps<{oauthUrl?: string}, {code: string; state: string}>) {
    const [authorizationCanceled, setAuthorizationCanceled] = useState(false);
    const [acknowledged, setAcknowledged] = useState(false);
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
            {canceledMessage}
          </Alert>
        )}
        <OAuthLoginStep
          oauthUrl={stepData?.oauthUrl}
          isLoading={isAdvancing}
          serviceName={serviceName}
          onOAuthCallback={handleOAuthCallback}
          authorizeDisabled={acknowledgement !== undefined && !acknowledged}
          description={
            acknowledgement === undefined ? (
              description
            ) : (
              <Stack gap="md">
                <Text>{description}</Text>
                <Flex as="label" align="start" gap="sm">
                  <Checkbox
                    checked={acknowledged}
                    onChange={event => setAcknowledged(event.target.checked)}
                    required
                  />
                  <Text bold={false}>{acknowledgement}</Text>
                </Flex>
              </Stack>
            )
          }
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
