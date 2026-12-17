import type {ContentBlock} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/types';
import type {
  DocsParams,
  OnboardingConfig,
  OnboardingStep,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';

import {AgentIntegration} from './agentIntegrations';

export interface AgentSetupStepsParams {
  docParams: DocsParams<any>;
  docs: OnboardingConfig;
  isPhpPlatform: boolean;
  isPythonPlatform: boolean;
  selectedIntegration: string | undefined;
}

export function getAgentTracingSetupSteps({
  docs,
  docParams,
}: AgentSetupStepsParams): OnboardingStep[] {
  return [
    ...(docs.install?.(docParams) || []),
    ...(docs.configure?.(docParams) || []),
    ...(docs.verify?.(docParams) || []),
  ];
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

/**
 * The agent tracing steps plus the steps Conversations needs: a conversation
 * ID for each chat and, optionally, the user behind it.
 */
export function getConversationSetupSteps({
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
