import {useState, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconCopy} from '@sentry/icons/copy';
import {IconDocs} from '@sentry/icons/docs';
import {IconTerminal} from '@sentry/icons/terminal';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';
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
      description={t(
        'Hand off to a coding agent, run one command, or follow the steps yourself.'
      )}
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
        <Button variant="primary" onClick={finishInstall}>
          {t('Continue')}
        </Button>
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
      <Tabs aria-label={t('Setup method')} value={method} onChange={setMethod}>
        {({TabList, TabPanels}) => (
          <Stack gap="2xl">
            <TabList>
              <TabList.Item key="agent" textValue={t('Coding agent')}>
                <Flex align="center" gap="sm">
                  <AgentLogos muted={method !== 'agent'} />
                  {t('Coding agent')}
                </Flex>
              </TabList.Item>
              <TabList.Item key="terminal" textValue={t('Terminal')}>
                <Flex align="center" gap="sm">
                  <IconTerminal size="sm" aria-hidden />
                  {t('Terminal')}
                </Flex>
              </TabList.Item>
              <TabList.Item key="manual" textValue={t('Manual setup')}>
                <Flex align="center" gap="sm">
                  <IconDocs size="sm" aria-hidden />
                  {t('Manual setup')}
                </Flex>
              </TabList.Item>
            </TabList>
            <TabPanels>
              <TabPanels.Item key="agent">
                <HandoffSetup
                  runId={runId}
                  intro={t(
                    'Paste this prompt into Claude Code, Cursor, or any coding agent that can run commands in your repo.'
                  )}
                  benefits={[
                    t('Installs the Sentry CLI and signs you in'),
                    t('Detects your stack and adds the right SDK'),
                    t('Sends a test error so you can see it work'),
                  ]}
                  copyLabel={t('Copy prompt')}
                  copiedMessage={t('Agent prompt copied to clipboard')}
                />
              </TabPanels.Item>
              <TabPanels.Item key="terminal">
                <HandoffSetup
                  runId={runId}
                  intro={t('Run this command in a terminal, in your repo.')}
                  benefits={[
                    t('Installs or updates the Sentry CLI'),
                    t('Signs you in with the one-time code'),
                    t('Prints the steps to set up the SDK'),
                  ]}
                  copyLabel={t('Copy command')}
                  copiedMessage={t('Command copied to clipboard')}
                  text={getHandoffInstallCommand}
                  formatText={formatHandoffInstallCommand}
                />
              </TabPanels.Item>
              <TabPanels.Item key="manual">
                <ManualSetup />
              </TabPanels.Item>
            </TabPanels>
          </Stack>
        )}
      </Tabs>
    </ChecklistStep>
  );
}

const CODING_AGENTS = ['claude_code', 'cursor', 'codex'];

// Brand logos keep their colors, so they are grey on the tabs not selected,
// like the tab labels and the other tabs' icons.
function AgentLogos({muted}: {muted: boolean}) {
  return (
    <LogoGroup as="span" gap="2xs" aria-hidden data-muted={muted || undefined}>
      {CODING_AGENTS.map(agent => (
        <PluginIcon key={agent} pluginId={agent} size={16} />
      ))}
    </LogoGroup>
  );
}

const LogoGroup = styled(Flex)`
  &[data-muted] {
    filter: grayscale(1);
    opacity: 0.6;
  }
`;

interface HandoffSetupProps {
  benefits: string[];
  copiedMessage: string;
  copyLabel: string;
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
      <Text variant="muted">{intro}</Text>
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

// Sits flush under the prompt box, which squares its own bottom corners.
const AttachedButton = styled(Button)`
  border-top-left-radius: 0;
  border-top-right-radius: 0;

  &::after {
    border-top-left-radius: 0;
    border-top-right-radius: 0;
  }
`;

function ManualSetup() {
  return (
    <Stack gap="3xl">
      <ChecklistDocs part="setup" />
      <Stack as="section" aria-label={t('Sentry CLI')} gap="lg">
        <Stack gap="xs">
          <Heading as="h3" size="lg">
            {t('Sentry CLI')}
          </Heading>
          <Text variant="muted">
            {t('Optional. Work with your issues and projects from a terminal.')}
          </Text>
        </Stack>
        <CodeBlock language="bash" alwaysShowCopyButton>
          {'curl https://cli.sentry.dev/install -fsS | bash'}
        </CodeBlock>
        <CodeBlock language="bash" alwaysShowCopyButton>
          {'sentry auth login'}
        </CodeBlock>
      </Stack>
    </Stack>
  );
}
