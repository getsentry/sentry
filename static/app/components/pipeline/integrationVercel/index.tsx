import {Fragment, useEffect, useRef} from 'react';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t, tct} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

function VercelOAuthStep({
  stepData,
  advance,
}: PipelineStepProps<{state: string}, {state: string}>) {
  // Vercel installs are initiated from the Vercel marketplace, which performs
  // the OAuth grant and forwards the `code` as initialData. Exchanging it needs
  // nothing from the user, so we advance immediately. The ref guards against
  // React strict mode double-firing the effect.
  const hasAutoAdvanced = useRef(false);
  useEffect(() => {
    if (!stepData?.state || hasAutoAdvanced.current) {
      return;
    }
    hasAutoAdvanced.current = true;
    advance({state: stepData.state});
  }, [stepData, advance]);

  return <Text>{t('Loading your Vercel account...')}</Text>;
}

interface VercelConfirmStepData {
  accountId: string;
  accountName: string;
  accountSlug: string;
  accountType: 'team' | 'user';
  organization: string;
}

function VercelConfirmInstallStep({
  stepData,
  advance,
  isAdvancing,
}: PipelineStepProps<VercelConfirmStepData, {accountId: string}>) {
  // Vercel starts the OAuth flow, so nothing ties an install link to the person
  // who opens it. Never auto-advance here: the user has to see which Vercel
  // account they are connecting before anything is installed.
  if (!stepData) {
    return null;
  }

  // Names aren't unique, so show the slug from the account's Vercel URL too.
  const account = (
    <Fragment>
      <Text as="span" bold>
        {stepData.accountName}
      </Text>{' '}
      ({stepData.accountSlug})
    </Fragment>
  );
  const organization = (
    <Text as="span" bold>
      {stepData.organization}
    </Text>
  );

  return (
    <Stack gap="lg" align="start">
      <Text>
        {stepData.accountType === 'team'
          ? tct(
              'You are about to connect the [account] Vercel team to the [organization] Sentry organization.',
              {account, organization}
            )
          : tct(
              'You are about to connect the [account] Vercel account to the [organization] Sentry organization.',
              {account, organization}
            )}
      </Text>
      <Text variant="warning">
        {t(
          'Only continue if you started this installation from Vercel yourself. Anyone can send you a link that connects their own Vercel account.'
        )}
      </Text>
      <Button
        variant="primary"
        busy={isAdvancing}
        onClick={() => advance({accountId: stepData.accountId})}
      >
        {t('Install Vercel integration')}
      </Button>
    </Stack>
  );
}

export const vercelIntegrationPipeline = {
  type: 'integration',
  provider: 'vercel',
  actionTitle: t('Installing Vercel Integration'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  // The marketplace code is single-use, so a restart can only fail.
  restartable: false,
  steps: [
    {
      stepId: 'oauth_login',
      shortDescription: t('Loading Vercel account'),
      component: VercelOAuthStep,
    },
    {
      stepId: 'vercel_confirm_install',
      shortDescription: t('Confirming installation'),
      component: VercelConfirmInstallStep,
    },
  ],
} as const satisfies PipelineDefinition;
