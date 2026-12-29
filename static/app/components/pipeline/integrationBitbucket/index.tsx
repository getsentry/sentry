import {useCallback} from 'react';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ConfirmInstallStep} from 'sentry/components/pipeline/shared/confirmInstallStep';
import {useRedirectPopupStep} from 'sentry/components/pipeline/shared/useRedirectPopupStep';
import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t, tct} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

interface AuthorizeStepData {
  authorizeUrl?: string;
}

interface AuthorizeAdvanceData {
  jwt: string;
}

function BitbucketAuthorizeStep({
  stepData,
  advance,
  isAdvancing,
}: PipelineStepProps<AuthorizeStepData, AuthorizeAdvanceData>) {
  const handleCallback = useCallback(
    (data: Record<string, string>) => {
      if (data.jwt) {
        advance({jwt: data.jwt});
      }
    },
    [advance]
  );

  const {openPopup, isWaitingForCallback, popupStatus} = useRedirectPopupStep({
    redirectUrl: stepData?.authorizeUrl,
    onCallback: handleCallback,
  });

  return (
    <Stack gap="lg" align="start">
      <Stack gap="sm">
        <Text>
          {t(
            'Connect your Bitbucket account by authorizing the Sentry add-on for Bitbucket.'
          )}
        </Text>
        {isWaitingForCallback && (
          <Text variant="muted" size="sm">
            {t('A popup should have opened to authorize with Bitbucket.')}
          </Text>
        )}
        {popupStatus === 'failed-to-open' && (
          <Text variant="danger" size="sm">
            {t(
              'The authorization popup was blocked by your browser. Please ensure popups are allowed and try again.'
            )}
          </Text>
        )}
      </Stack>
      {isWaitingForCallback && !isAdvancing ? (
        <Button size="sm" onClick={openPopup}>
          {t('Reopen authorization window')}
        </Button>
      ) : (
        <Button
          size="sm"
          variant="primary"
          onClick={openPopup}
          busy={isAdvancing}
          disabled={!stepData?.authorizeUrl}
        >
          {t('Authorize Bitbucket')}
        </Button>
      )}
    </Stack>
  );
}

interface ForgeConfirmStepData {
  organization: string;
  state: string;
  workspace: string;
}

function BitbucketForgeConfirmInstallStep({
  stepData,
  advance,
  isAdvancing,
}: PipelineStepProps<ForgeConfirmStepData, {state: string}>) {
  // Forge installs start from the Sentry page in the workspace's Bitbucket
  // settings, which links here with the workspace already bound to the pipeline.
  return (
    <ConfirmInstallStep
      heading={t('Connect Bitbucket to Sentry')}
      description={tct(
        "You are about to connect a Bitbucket workspace to the [organization] Sentry organization. Anyone in the organization will be able to add the workspace's repositories to Sentry.",
        {
          organization: (
            <Text as="span" bold>
              {stepData?.organization}
            </Text>
          ),
        }
      )}
      workspaceLabel={t('Bitbucket workspace:')}
      workspace={stepData?.workspace}
      buttonLabel={t('Install Bitbucket integration')}
      state={stepData?.state}
      advance={advance}
      isAdvancing={isAdvancing}
    />
  );
}

export const bitbucketIntegrationPipeline = {
  type: 'integration',
  provider: 'bitbucket',
  actionTitle: t('Installing Bitbucket Integration'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  steps: [
    {
      stepId: 'authorize',
      shortDescription: t('Authorizing Bitbucket'),
      component: BitbucketAuthorizeStep,
    },
    {
      // Reached from the Forge app's settings page link instead of authorize.
      stepId: 'bitbucket_forge_confirm_install',
      shortDescription: t('Confirming installation'),
      component: BitbucketForgeConfirmInstallStep,
    },
  ],
} as const satisfies PipelineDefinition;
