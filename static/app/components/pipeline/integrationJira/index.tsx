import {Text} from '@sentry/scraps/text';

import {ConfirmInstallStep} from 'sentry/components/pipeline/shared/confirmInstallStep';
import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t, tct} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';

interface JiraConfirmStepData {
  baseUrl: string;
  organization: string;
  state: string;
}

function JiraConfirmInstallStep({
  stepData,
  advance,
  isAdvancing,
}: PipelineStepProps<JiraConfirmStepData, {state: string}>) {
  // Jira installs are initiated from the Atlassian Marketplace, so the install
  // data is already bound to pipeline state by the time the modal opens.
  return (
    <ConfirmInstallStep
      heading={t('Connect Jira to Sentry')}
      description={tct(
        'You are about to connect a Jira workspace to the [organization] Sentry organization. Anyone in the organization will be able to create and link Jira issues using this installation.',
        {
          organization: (
            <Text as="span" bold>
              {stepData?.organization}
            </Text>
          ),
        }
      )}
      workspaceLabel={t('Jira workspace:')}
      workspace={stepData?.baseUrl}
      buttonLabel={t('Install Jira integration')}
      state={stepData?.state}
      advance={advance}
      isAdvancing={isAdvancing}
    />
  );
}

export const jiraIntegrationPipeline = {
  type: 'integration',
  provider: 'jira',
  actionTitle: t('Installing Jira Integration'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  steps: [
    {
      stepId: 'jira_confirm_install',
      shortDescription: t('Confirming installation'),
      component: JiraConfirmInstallStep,
    },
  ],
} as const satisfies PipelineDefinition;
