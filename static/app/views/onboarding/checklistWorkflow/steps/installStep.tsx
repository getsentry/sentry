import {useState} from 'react';
import {IconCopy} from '@sentry/icons/copy';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {AgentHandoffPrompt} from 'sentry/components/agentHandoff/agentHandoffPrompt';
import {getHandoffInstallCommand} from 'sentry/components/agentHandoff/handoffPrompt';
import {HandoffPromptError} from 'sentry/components/agentHandoff/handoffPromptParts';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
import {useAgentHandoff} from 'sentry/components/agentHandoff/useAgentHandoff';
import type {AgenticRunSession} from 'sentry/components/onboarding/agenticProgress/types';
import {useAgenticProgressInit} from 'sentry/components/onboarding/agenticProgress/useAgenticProgressInit';
import {Benefit} from 'sentry/components/onboarding/benefit';
import {SdkDocumentation} from 'sentry/components/onboarding/gettingStartedDoc/sdkDocumentation';
import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';
import {FRAMEWORKS} from 'sentry/views/onboarding/checklistWorkflow/frameworks';

type SetupMethod = 'agent' | 'terminal' | 'manual';

const PRODUCT_SOLUTIONS = new Set<string>(Object.values(ProductSolution));
const MASKED_HANDOFF_CODE = 'sntryh_****';

export function InstallStep() {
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
              <TabList.Item key="agent">{t('Coding agent')}</TabList.Item>
              <TabList.Item key="terminal">{t('Terminal')}</TabList.Item>
              <TabList.Item key="manual">{t('Manual setup')}</TabList.Item>
            </TabList>
            <TabPanels>
              <TabPanels.Item key="agent">
                <AgentSetup runId={runId} />
              </TabPanels.Item>
              <TabPanels.Item key="terminal">
                <TerminalSetup runId={runId} />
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

function AgentSetup({runId}: {runId: string | null}) {
  return (
    <Stack gap="xl">
      <Text variant="muted">
        {t(
          'Paste this prompt into Claude Code, Cursor, or any coding agent that can run commands in your repo.'
        )}
      </Text>
      <Stack as="ul" gap="md" margin="0" padding="0">
        <Benefit>{t('Installs the Sentry CLI and signs you in')}</Benefit>
        <Benefit>{t('Detects your stack and adds the right SDK')}</Benefit>
        <Benefit>{t('Sends a test error so you can see it work')}</Benefit>
      </Stack>
      <AgentHandoffPrompt
        context={runId ? {runId} : null}
        feedbackSource="onboarding-checklist-agent-setup"
        flow={AgentHandoffFlow.ONBOARDING}
      />
    </Stack>
  );
}

function TerminalSetup({runId}: {runId: string | null}) {
  const context = runId ? {runId} : null;
  const handoff = useAgentHandoff(
    AgentHandoffFlow.ONBOARDING,
    context,
    getHandoffInstallCommand
  );

  function copyCommand() {
    if (handoff.isPending) {
      return;
    }
    void handoff
      .copyPrompt()
      .then(() => toast.success(t('Command copied to clipboard')))
      .catch(() => null);
  }

  return (
    <Stack gap="xl">
      <Text variant="muted">
        {t(
          'Run this in your repo. It installs the Sentry CLI, signs you in with a one-time code, and then the CLI walks you through the setup.'
        )}
      </Text>
      {/* The code is minted on copy, so the shown command keeps it masked. */}
      <CodeBlock language="bash" hideCopyButton>
        {getHandoffInstallCommand(MASKED_HANDOFF_CODE)}
      </CodeBlock>
      <HandoffPromptError
        canRetry={context !== null}
        error={handoff.error}
        isRetrying={handoff.isPending}
        onRetry={copyCommand}
      />
      <Button
        disabled={context === null}
        icon={<IconCopy />}
        variant="primary"
        onClick={copyCommand}
      >
        {t('Copy command')}
      </Button>
    </Stack>
  );
}

function ManualSetup() {
  return (
    <Stack gap="3xl">
      <ManualDocs />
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

function ManualDocs() {
  const organization = useOrganization();
  const {projectPick} = useChecklistData();
  const {selections} = useChecklistSelections();
  const framework = FRAMEWORKS.find(p => p.id === selections.platform);

  if (projectPick === null) {
    return <Loading label={t('Loading projects')} />;
  }
  if (projectPick.kind === 'create' || !framework) {
    return (
      <Text variant="muted">
        {t('The setup steps show once there is a project and a framework.')}
      </Text>
    );
  }

  return (
    <SdkDocumentation
      organization={organization}
      platform={framework}
      project={projectPick.project}
      // The docs only take the products they have a switch for.
      activeProductSelection={(selections.products ?? []).filter(
        (product): product is ProductSolution => PRODUCT_SOLUTIONS.has(product)
      )}
      hideProductSelection
    />
  );
}
