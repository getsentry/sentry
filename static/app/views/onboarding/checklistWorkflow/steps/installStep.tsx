import {useState, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconCopy} from '@sentry/icons/copy';
import {IconTerminal} from '@sentry/icons/terminal';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {
  formatHandoffInstallCommand,
  getHandoffInstallCommand,
} from 'sentry/components/agentHandoff/handoffPrompt';
import {
  HandoffPromptBox,
  HandoffPromptError,
} from 'sentry/components/agentHandoff/handoffPromptParts';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
import {useAgentHandoff} from 'sentry/components/agentHandoff/useAgentHandoff';
import {FeedbackButton} from 'sentry/components/feedbackButton/feedbackButton';
import type {AgenticRunSession} from 'sentry/components/onboarding/agenticProgress/types';
import {useAgenticProgressInit} from 'sentry/components/onboarding/agenticProgress/useAgenticProgressInit';
import {Benefit} from 'sentry/components/onboarding/benefit';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';

import {ChecklistDocs} from './checklistDocs';

type SetupMethod = 'agent' | 'terminal' | 'manual';

export function InstallStep() {
  const {finishInstall} = useChecklistSelections();
  const [method, setMethod] = useState<SetupMethod>('agent');
  const [agentSession, setAgentSession] = useState<AgenticRunSession>();
  // The agent prompt and the install command both carry a handoff code, and a
  // code belongs to a run, so the run starts with the step.
  const {query: agentRun, restartRun} = useAgenticProgressInit({
    createOnboardingCode: false,
    enabled: true,
    origin: 'onboarding',
    session: agentSession,
    onSessionChange: setAgentSession,
  });
  const runId = agentRun.data?.runId ?? null;

  return (
    <ChecklistStep
      title={t('Set up Sentry')}
      footerStart={
        method === 'manual' ? null : (
          <FeedbackButton
            size="xs"
            feedbackOptions={{
              tags: {'feedback.source': 'onboarding-checklist-agent-setup'},
            }}
          >
            {t('Give feedback')}
          </FeedbackButton>
        )
      }
      footerEnd={
        // The agent and the command finish setup on their own, so only manual
        // setup needs a way forward.
        method === 'manual' ? (
          <Button variant="primary" onClick={finishInstall}>
            {t('Continue')}
          </Button>
        ) : null
      }
    >
      {agentRun.isError ? (
        <Alert
          variant="danger"
          showIcon
          trailingItems={
            <Button size="xs" onClick={restartRun}>
              {t('Try again')}
            </Button>
          }
        >
          {t('Could not prepare a handoff code. Try again or set up manually.')}
        </Alert>
      ) : null}
      <Stack gap="2xl">
        <SegmentedControl<SetupMethod>
          aria-label={t('Setup method')}
          value={method}
          onChange={setMethod}
        >
          <SegmentedControl.Item key="agent">{t('Coding agent')}</SegmentedControl.Item>
          <SegmentedControl.Item key="terminal">{t('Terminal')}</SegmentedControl.Item>
          <SegmentedControl.Item key="manual">{t('Manual setup')}</SegmentedControl.Item>
        </SegmentedControl>
        {method === 'agent' ? (
          <HandoffSetup
            runId={runId}
            icon={<AgentLogos />}
            intro={t(
              'Paste this prompt into your coding agent. It sets up Sentry for you.'
            )}
            benefits={[
              t('Installs the Sentry CLI and signs you in'),
              t('Detects your stack and adds the right SDK'),
              t('Sends a test error so you can see it work'),
            ]}
            copyLabel={t('Copy prompt')}
            copiedMessage={t('Agent prompt copied to clipboard')}
          />
        ) : method === 'terminal' ? (
          <HandoffSetup
            runId={runId}
            icon={<IconTerminal size="lg" aria-hidden />}
            intro={t('Run this command in a terminal, in your repo.')}
            benefits={[
              t('Installs or updates the Sentry CLI'),
              t('Signs you in with the one-time code'),
              t('Prints the steps to set up the SDK'),
            ]}
            copyLabel={t('Copy command')}
            copiedMessage={t('Command copied to clipboard')}
            text={code => <ShellCommand>{getHandoffInstallCommand(code)}</ShellCommand>}
            formatText={formatHandoffInstallCommand}
          />
        ) : (
          <ChecklistDocs part="setup" />
        )}
      </Stack>
    </ChecklistStep>
  );
}

const CODING_AGENTS = ['claude_code', 'codex', 'cursor'];

function AgentLogos() {
  return (
    <Flex as="span" gap="xs" aria-hidden>
      {CODING_AGENTS.map(agent => (
        <PluginIcon key={agent} pluginId={agent} size={24} />
      ))}
    </Flex>
  );
}

interface HandoffSetupProps {
  benefits: string[];
  copiedMessage: string;
  copyLabel: string;
  icon: ReactNode;
  intro: string;
  runId: string | null;
  /**
   * Builds the copied text around the minted code. Defaults to the agent prompt.
   */
  formatText?: (code: string) => string;
  /**
   * Builds the shown text around the masked code. Defaults to the agent prompt.
   */
  text?: (code: ReactNode) => ReactNode;
}

/**
 * The two ways to use a handoff code: a prompt for a coding agent, or a
 * command for a terminal. The code is minted on copy, so the box masks it.
 */
function HandoffSetup({
  benefits,
  copiedMessage,
  copyLabel,
  formatText,
  icon,
  intro,
  runId,
  text,
}: HandoffSetupProps) {
  const context = runId ? {runId} : null;
  const handoff = useAgentHandoff(AgentHandoffFlow.ONBOARDING, context, formatText);

  function copy() {
    if (handoff.isPending) {
      return;
    }
    void handoff
      .copyPrompt()
      .then(() => toast.success(copiedMessage))
      .catch(() => null);
  }

  return (
    <Stack gap="xl">
      <MethodIntro icon={icon}>{intro}</MethodIntro>
      <Stack as="ul" gap="md" margin="0" padding="0">
        {benefits.map(benefit => (
          <Benefit key={benefit}>{benefit}</Benefit>
        ))}
      </Stack>
      <Stack>
        <HandoffPromptBox
          attached
          flow={AgentHandoffFlow.ONBOARDING}
          context={context}
          onCopyPrompt={copy}
          size="md"
          text={text}
        />
        <AttachedButton
          disabled={context === null}
          icon={<IconCopy />}
          variant="primary"
          onClick={copy}
        >
          {copyLabel}
        </AttachedButton>
      </Stack>
      <HandoffPromptError
        canRetry={context !== null}
        error={handoff.error}
        isRetrying={handoff.isPending}
        onRetry={copy}
      />
    </Stack>
  );
}

// The prompt is a pseudo-element, so selecting or copying the command leaves
// it out. Wrapped lines indent past it.
const ShellCommand = styled('span')`
  display: block;
  position: relative;
  padding-left: 2ch;

  &::before {
    content: '>';
    position: absolute;
    left: 0;
    color: ${p => p.theme.tokens.content.secondary};
    user-select: none;
  }
`;

// Sits flush under the prompt box, which squares its own bottom corners.
const AttachedButton = styled(Button)`
  border-top-left-radius: 0;
  border-top-right-radius: 0;

  &::after {
    border-top-left-radius: 0;
    border-top-right-radius: 0;
  }
`;

function MethodIntro({children, icon}: {children: ReactNode; icon: ReactNode}) {
  return (
    <Flex align="center" justify="between" gap="xl">
      <Text as="p" variant="muted" size="md">
        {children}
      </Text>
      <Flex flexShrink={0}>{icon}</Flex>
    </Flex>
  );
}
