import agentTracingEmptyStateImg from 'sentry-images/spot/agent-tracing-empty-state.svg';

import {Button} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {ContentBlock} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/types';
import type {OnboardingStep} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {useLoadGettingStarted} from 'sentry/components/onboarding/gettingStartedDoc/utils/useLoadGettingStarted';
import {ProductEmptyState} from 'sentry/components/productEmptyState/productEmptyState';
import {otherPlatform, allPlatforms as platforms} from 'sentry/data/platforms';
import {t, tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  AGENT_TRACING_AGENT_STEPS,
  AgentTracingManualSetup,
  isUnsupportedAgentTracingPlatform,
  UnsupportedPlatformEmptyState,
  type AgentSetupStepsParams,
} from 'sentry/views/insights/pages/agents/agentTracingEmptyState';
import {AgentIntegration} from 'sentry/views/insights/pages/agents/utils/agentIntegrations';
import {
  PulsingIndicator,
  useOnboardingProject,
  useSpanWaiter,
} from 'sentry/views/insights/pages/onboardingUtils';

import {Referrer} from './utils/referrers';

const CONVERSATIONS_BENEFITS = [
  t('Follow the full thread of messages between users and agents'),
  t('Inspect tool calls, handoffs, and model responses in context'),
  t('Pinpoint where conversations went wrong with detailed traces'),
];

function FirstConversationFooter({
  project,
  onDismiss,
}: {
  onDismiss: () => void;
  project: Project;
}) {
  const spanRequest = useSpanWaiter({
    project,
    search: 'has:gen_ai.conversation.id',
    referrer: Referrer.ONBOARDING,
  });
  const hasEvents = Boolean(spanRequest.data?.length);

  if (!hasEvents) {
    return (
      <Flex align="center" gap="md">
        <Text size="md" variant="accent">
          {t("Waiting for this project's first conversation")}
        </Text>
        <PulsingIndicator />
      </Flex>
    );
  }

  return (
    <Flex align="center" justify="between" gap="md">
      <Text size="md" variant="success">
        {t("We've received this project's first conversation!")}
      </Text>
      <Button
        variant="primary"
        analyticsEventKey="conversations.onboarding.interaction"
        analyticsEventName="Conversations: Onboarding Interaction"
        analyticsParams={{action: 'view_conversations'}}
        onClick={onDismiss}
      >
        {t('View Conversations')}
      </Button>
    </Flex>
  );
}

function getConversationIdStep(
  integration: string,
  platform: 'javascript' | 'php' | 'python',
  jsPackageName = '@sentry/node'
): OnboardingStep {
  const isOpenAI =
    integration === AgentIntegration.OPENAI ||
    integration === AgentIntegration.OPENAI_AGENTS;

  if (platform === 'php') {
    return {
      title: t('Enable Conversations'),
      content: [
        {
          type: 'text',
          text: tct(
            'Make your Laravel AI agent conversational with the [code:Conversational] contract and [code:RemembersConversations] trait:',
            {code: <code />}
          ),
        },
        {
          type: 'code',
          language: 'php',
          code: `<?php
// ...

use Laravel\\Ai\\Concerns\\RemembersConversations;
use Laravel\\Ai\\Contracts\\Agent;
use Laravel\\Ai\\Contracts\\Conversational;
use Laravel\\Ai\\Promptable;

class MyAgent implements Agent, Conversational
{
    use Promptable, RemembersConversations;

    // ...
}`,
        },
      ],
    };
  }

  const conversationIdCodeBlock: ContentBlock =
    platform === 'python'
      ? {
          type: 'code',
          language: 'python',
          code: `import sentry_sdk.ai

# Call this at the start of each conversation
sentry_sdk.ai.set_conversation_id("my-conversation-123")`,
        }
      : {
          type: 'code',
          language: 'javascript',
          code: `import * as Sentry from "${jsPackageName}";

// Call this at the start of each conversation
Sentry.setConversationId("my-conversation-123");`,
        };

  const content: ContentBlock[] = [
    {
      type: 'text',
      text: t(
        'Group related LLM calls into a single conversation thread by setting an ID at the start:'
      ),
    },
    conversationIdCodeBlock,
    ...(isOpenAI
      ? [
          {
            type: 'alert' as const,
            alertType: 'info' as const,
            text: t(
              "Alternatively, you can pass the conversation property to OpenAI's API and Sentry will automatically track the conversation ID."
            ),
          },
        ]
      : []),
  ];

  return {title: t('Set Conversation ID'), content};
}

function getSetUserStep(
  isPython: boolean,
  jsPackageName = '@sentry/node'
): OnboardingStep {
  const content: ContentBlock[] = [
    {
      type: 'text',
      text: t(
        'Identify the user behind each conversation so the Conversations view can show who sent each message:'
      ),
    },
    isPython
      ? {
          type: 'code' as const,
          language: 'python',
          code: `import sentry_sdk

# Call this once per request / session, before any AI calls
sentry_sdk.set_user({"id": "user_123", "email": "jane@example.com", "username": "jane"})`,
        }
      : {
          type: 'code' as const,
          language: 'javascript',
          code: `import * as Sentry from "${jsPackageName}";

// Call this once per request / session, before any AI calls
Sentry.setUser({ id: "user_123", email: "jane@example.com", username: "jane" });`,
        },
  ];

  return {title: t('Identify Users (optional)'), content};
}

function getPhpConversationVerifyStep(): OnboardingStep {
  return {
    type: StepType.VERIFY,
    content: [
      {
        type: 'text',
        text: tct(
          'Verify Conversations by continuing an existing Laravel AI conversation with [code:->continue()]:',
          {code: <code />}
        ),
      },
      {
        type: 'code',
        language: 'php',
        code: `<?php

use App\\Ai\\Agents\\MyAgent;

$response = (new MyAgent)
    ->continue('my-conversation-123', as: auth()->user())
    ->prompt('Make it shorter.');`,
      },
    ],
  };
}

const INTEGRATIONS_WITH_AUTOMATIC_CONVERSATION_IDS = new Set<string>([
  AgentIntegration.EVE,
  AgentIntegration.FLUE,
  AgentIntegration.MASTRA,
  AgentIntegration.PI,
]);

function getConversationSteps({
  docParams,
  docs,
  isPhpPlatform,
  isPythonPlatform,
  selectedIntegration = AgentIntegration.VERCEL_AI,
}: AgentSetupStepsParams): OnboardingStep[] {
  const jsPackageName = docs.sdkImportSpecifier?.(docParams) ?? '@sentry/node';
  const setsConversationIdAutomatically =
    INTEGRATIONS_WITH_AUTOMATIC_CONVERSATION_IDS.has(selectedIntegration);

  return [
    ...(docs.install?.(docParams) || []),
    ...(docs.configure?.(docParams) || []),
    ...(setsConversationIdAutomatically
      ? []
      : [
          getConversationIdStep(
            selectedIntegration,
            isPythonPlatform ? 'python' : isPhpPlatform ? 'php' : 'javascript',
            jsPackageName
          ),
        ]),
    ...(isPhpPlatform ? [] : [getSetUserStep(isPythonPlatform, jsPackageName)]),
    ...(isPhpPlatform
      ? [getPhpConversationVerifyStep()]
      : docs.verify?.(docParams) || []),
  ];
}

export function ConversationsEmptyState({onDismiss}: {onDismiss: () => void}) {
  const project = useOnboardingProject();
  const organization = useOrganization();

  const currentPlatform = project?.platform
    ? platforms.find(p => p.id === project.platform)
    : undefined;

  const {isLoading, docs, dsn, projectKeyId} = useLoadGettingStarted({
    platform: currentPlatform || otherPlatform,
    orgSlug: organization.slug,
    projSlug: project?.slug,
  });

  if (!project) {
    return <div>{t('No project found')}</div>;
  }

  if (isUnsupportedAgentTracingPlatform(project.platform)) {
    return (
      <UnsupportedPlatformEmptyState
        project={project}
        currentPlatform={currentPlatform}
      />
    );
  }

  if (isLoading) {
    return <LoadingIndicator />;
  }

  return (
    <ProductEmptyState
      title={t('See Exactly What Your Agent Said')}
      benefits={CONVERSATIONS_BENEFITS}
      media={
        <Container pointerEvents="none">
          <Image src={agentTracingEmptyStateImg} alt="" height="180px" width="auto" />
        </Container>
      }
      agentSteps={AGENT_TRACING_AGENT_STEPS}
      product="agent_tracing"
      productName={t('Conversations')}
      project={project}
      feedbackSource="conversations-onboarding"
      manualSetup={
        <AgentTracingManualSetup
          agentMonitoringDocs={docs?.agentMonitoringOnboarding}
          currentPlatform={currentPlatform}
          dsn={dsn}
          project={project}
          projectKeyId={projectKeyId}
          getSteps={getConversationSteps}
          showConversationsNote={false}
        />
      }
      footer={<FirstConversationFooter project={project} onDismiss={onDismiss} />}
    />
  );
}
