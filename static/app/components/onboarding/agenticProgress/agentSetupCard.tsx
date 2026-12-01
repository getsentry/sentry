import {Fragment} from 'react';

import {Tag} from '@sentry/scraps/badge';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {AgentHandoffPrompt} from 'sentry/components/agentHandoff/agentHandoffPrompt';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
import {Benefit} from 'sentry/components/onboarding/benefit';
import {t} from 'sentry/locale';

import type {AgenticProgressRun} from './types';

export type AgentSetupCopySource = 'prompt';

interface AgentSetupCardProps {
  flow: AgentHandoffFlow;
  onCopyCommand: (source: AgentSetupCopySource, handoffId: string) => void;
  onSelectSnippet: (source: AgentSetupCopySource) => void;
  run: AgenticProgressRun | undefined;
  feedbackSource?: string;
  /** Shown above the prompt, for anything the member should tell their agent. */
  notice?: React.ReactNode;
}

export function AgentSetupCard({
  feedbackSource = 'onboarding-agent-setup',
  flow,
  onCopyCommand,
  notice,
  onSelectSnippet,
  run,
}: AgentSetupCardProps) {
  return (
    <Fragment>
      <Stack gap="2xs">
        <Flex align="center" justify="between" gap="md" wrap="wrap">
          <Heading as="h3" size="lg">
            {t('Let your agent set up Sentry')}
          </Heading>
          <Tag variant="info">{t('Recommended')}</Tag>
        </Flex>
        <Text as="p" size="lg" variant="secondary">
          {t('Paste one prompt and your agent does the rest')}
        </Text>
      </Stack>

      <Stack as="ul" role="list" gap="sm" padding="xl 0" margin="0">
        <Benefit>{t('Detects your stack and installs the Sentry CLI')}</Benefit>
        <Benefit>{t('Installs and configures the right SDKs')}</Benefit>
        <Benefit>{t('Sends a test error to confirm it works')}</Benefit>
      </Stack>

      {notice ? <Container paddingBottom="xl">{notice}</Container> : null}

      <AgentHandoffPrompt
        context={run ? {runId: run.runId} : null}
        feedbackSource={feedbackSource}
        flow={flow}
        onCopySuccess={handoffId => onCopyCommand('prompt', handoffId)}
        onSelect={() => onSelectSnippet('prompt')}
      />
    </Fragment>
  );
}
