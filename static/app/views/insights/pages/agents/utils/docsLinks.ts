import {t} from 'sentry/locale';

export const AI_INSTRUMENTATION_DOCS_LINKS = {
  python: 'https://docs.sentry.io/platforms/python/agent-tracing/',
  javascript: 'https://docs.sentry.io/platforms/javascript/guides/node/agent-tracing/',
} as const;

export const AI_AGENTS_GETTING_STARTED_DOCS_LINK =
  'https://docs.sentry.io/product/agents/getting-started/';

export const AI_CONVERSATIONS_DOCS_LINK =
  'https://docs.sentry.io/product/agents/conversations/';

/**
 * Resolves the AI agents instrumentation docs link, which document how to
 * capture agent inputs and outputs. Accepts either a project platform
 * (e.g. `javascript-react`, `node`, `bun`, `deno`) or an SDK language
 * (`javascript`, `python`). Platforms without a dedicated guide fall back to
 * the platform-agnostic getting-started page.
 */
export function getAiInstrumentationDocsLink(platformOrLanguage?: string): string {
  if (
    platformOrLanguage?.startsWith('javascript') ||
    platformOrLanguage?.startsWith('node') ||
    platformOrLanguage === 'bun' ||
    platformOrLanguage === 'deno'
  ) {
    return AI_INSTRUMENTATION_DOCS_LINKS.javascript;
  }
  if (platformOrLanguage?.startsWith('python')) {
    return AI_INSTRUMENTATION_DOCS_LINKS.python;
  }
  return AI_AGENTS_GETTING_STARTED_DOCS_LINK;
}

export interface AgentTracingDocsLink {
  href: string;
  title: string;
}

function getReactNativeAiIntegrationDocs(baseUrl: string): AgentTracingDocsLink[] {
  return [
    {title: t('OpenAI integration'), href: `${baseUrl}openai/`},
    {title: t('Anthropic integration'), href: `${baseUrl}anthropic/`},
    {title: t('Google Gen AI integration'), href: `${baseUrl}google-genai/`},
    {title: t('LangChain integration'), href: `${baseUrl}langchain/`},
  ];
}

/**
 * Docs for instrumenting agents on platforms the agent tracing setup doesn't
 * support. Empty when the platform has none.
 */
export function getUnsupportedPlatformAgentTracingDocs(
  platform: string
): AgentTracingDocsLink[] {
  if (platform.startsWith('dotnet')) {
    return [
      {
        title: t('Instrument Agents for .NET'),
        href: 'https://docs.sentry.io/platforms/dotnet/tracing/instrumentation/ai-agents-module/',
      },
    ];
  }
  if (platform.startsWith('ruby')) {
    return [
      {
        title: t('Instrument Agents for Ruby'),
        href: 'https://docs.sentry.io/platforms/ruby/tracing/instrumentation/custom-instrumentation/ai-agents-module/',
      },
    ];
  }
  if (platform === 'expo') {
    return getReactNativeAiIntegrationDocs(
      'https://docs.sentry.io/platforms/react-native/guides/expo/integrations/'
    );
  }
  if (platform === 'react-native') {
    return getReactNativeAiIntegrationDocs(
      'https://docs.sentry.io/platforms/react-native/integrations/'
    );
  }
  return [];
}
