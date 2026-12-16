import {useState} from 'react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {AgentHandoffPrompt} from 'sentry/components/agentHandoff/agentHandoffPrompt';
import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';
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

type SetupMethod = 'agent' | 'cli' | 'manual';

const PRODUCT_SOLUTIONS = new Set<string>(Object.values(ProductSolution));

export function InstallStep() {
  const [method, setMethod] = useState<SetupMethod>('agent');
  // Kept here, so switching tabs does not start a new agent run.
  const [agentSession, setAgentSession] = useState<AgenticRunSession>();

  return (
    <ChecklistStep
      title={t('Set up Sentry')}
      description={t('Use a coding agent, the CLI, or follow the steps yourself.')}
    >
      <Tabs aria-label={t('Setup method')} value={method} onChange={setMethod}>
        {({TabList, TabPanels}) => (
          <Stack gap="2xl">
            <TabList>
              <TabList.Item key="agent">{t('Coding agent')}</TabList.Item>
              <TabList.Item key="cli">{t('Sentry CLI')}</TabList.Item>
              <TabList.Item key="manual">{t('Manual setup')}</TabList.Item>
            </TabList>
            <TabPanels>
              <TabPanels.Item key="agent">
                <AgentSetup session={agentSession} onSessionChange={setAgentSession} />
              </TabPanels.Item>
              <TabPanels.Item key="cli">
                <CliSetup />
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

function AgentSetup({
  onSessionChange,
  session,
}: {
  onSessionChange: (session: AgenticRunSession) => void;
  session: AgenticRunSession | undefined;
}) {
  // The handoff code in the prompt is tied to a run, so the run starts when
  // this tab first shows.
  const {query, restartRun} = useAgenticProgressInit({
    createOnboardingCode: false,
    enabled: true,
    origin: 'onboarding',
    session,
    onSessionChange,
  });
  const run = query.data;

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
      {query.isError ? (
        <Alert
          variant="danger"
          showIcon
          trailingItems={
            <Button size="xs" onClick={restartRun}>
              {t('Try again')}
            </Button>
          }
        >
          {t('Could not prepare agent setup. Try again or set up manually.')}
        </Alert>
      ) : null}
      <AgentHandoffPrompt
        context={run ? {runId: run.runId} : null}
        feedbackSource="onboarding-checklist-agent-setup"
        flow={AgentHandoffFlow.ONBOARDING}
      />
    </Stack>
  );
}

function CliSetup() {
  return (
    <Stack gap="xl">
      <Text variant="muted">
        {t('Run these in a terminal to install the Sentry CLI and sign in.')}
      </Text>
      <Stack gap="md">
        <Text bold>{t('1. Install the CLI')}</Text>
        <CodeBlock language="bash" alwaysShowCopyButton>
          {'curl https://cli.sentry.dev/install -fsS | bash'}
        </CodeBlock>
      </Stack>
      <Stack gap="md">
        <Text bold>{t('2. Sign in')}</Text>
        <CodeBlock language="bash" alwaysShowCopyButton>
          {'sentry auth login'}
        </CodeBlock>
      </Stack>
    </Stack>
  );
}

function ManualSetup() {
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
