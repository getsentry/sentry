import {ExternalLink} from '@sentry/scraps/link';

import type {ContentBlock} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/types';
import type {OnboardingConfig} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';

import {getImport} from './utils';

export function getFeedbackSnippet(packageName: `@sentry/${string}`) {
  return `${getImport(packageName, 'esm-only').join('\n')}

Sentry.captureFeedback({message: "The search filters reset when I go back."});`;
}

export function getNodeFeedbackOnboarding(
  packageName: `@sentry/${string}` = '@sentry/node'
): OnboardingConfig {
  return getServerFeedbackOnboarding({
    userFeedback: {
      type: 'code',
      language: 'javascript',
      code: getFeedbackSnippet(packageName),
    },
    agentSetup: dsn => [
      {
        type: 'text',
        text: tct(
          'Let agents report missing or broken tools. Install [code:@sentry/mcp] at the same version as your Sentry SDK (11.24.0 or later). Add the integration to your existing [code:Sentry.init] call.',
          {code: <code />}
        ),
      },
      {
        type: 'code',
        language: 'javascript',
        code: `${getImport(packageName, 'esm-only').join('\n')}
import { mcpFeedbackIntegration } from "@sentry/mcp";

Sentry.init({
  dsn: "${dsn}",
  integrations: [mcpFeedbackIntegration()],
});`,
      },
      {
        type: 'text',
        text: tct(
          'If Sentry doesn’t already instrument your [code:McpServer], call [code:Sentry.wrapMcpServerWithSentry(server)] before connecting it.',
          {code: <code />}
        ),
      },
    ],
  });
}

export function getServerFeedbackOnboarding({
  userFeedback,
  agentSetup = manualAgentSetup,
  agentDocs = 'https://docs.sentry.io/platforms/javascript/guides/node/mcp-monitoring/agent-feedback/',
}: {
  userFeedback: ContentBlock;
  agentDocs?: string;
  agentSetup?: (dsn: string) => ContentBlock[];
}): OnboardingConfig {
  return {
    install: () => [],
    configure: params => [
      {
        title: t('Send user feedback from your server'),
        content: [
          {
            type: 'text',
            text: tct(
              'Call [code:captureFeedback] in a request handler after Sentry initializes. Replace the sample text with the submitted message.',
              {code: <code />}
            ),
          },
          userFeedback,
          {
            type: 'text',
            text: t('Find your test report in Issues → Feedback for this project.'),
          },
          {
            type: 'text',
            text: tct(
              'Want to collect feedback in the browser? [link:Set up the User Feedback Widget].',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/platforms/javascript/user-feedback/#user-feedback-widget" />
                ),
              }
            ),
          },
        ],
      },
      {
        title: t('Collect agent feedback from your MCP server'),
        content: [
          ...agentSetup(params.dsn.public),
          {
            type: 'text',
            text: tct(
              'Reconnect your MCP client and ask an agent to report a tool problem with [code:submit_feedback]. [link:Agent feedback docs]',
              {code: <code />, link: <ExternalLink href={agentDocs} />}
            ),
          },
        ],
      },
    ],
    verify: () => [],
  };
}

function manualAgentSetup(): ContentBlock[] {
  return [
    {
      type: 'text',
      text: tct(
        'Let agents report missing or broken tools. Install [code:@sentry/mcp] at the same version as your Sentry SDK (11.24.0 or later). Register the tool on your [code:McpServer] before connecting it.',
        {code: <code />}
      ),
    },
    {
      type: 'code',
      language: 'javascript',
      code: `import { addFeedbackTool } from "@sentry/mcp";

addFeedbackTool(server);`,
    },
  ];
}
