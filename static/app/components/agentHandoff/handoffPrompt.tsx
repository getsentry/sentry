import {Fragment, type ReactNode} from 'react';

import {reactNodeToText} from 'sentry/components/onboarding/utils/stepsToMarkdown';
import {tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';

import {
  AgentHandoffFlow,
  type AddFeatureProduct,
  type AgentHandoffContext,
} from './types';

// Keep these in sync with the backend labels, so agents get the same prompt
// whichever client produced it.
const ADD_FEATURE_PRODUCT_LABELS: Record<AddFeatureProduct, string> = {
  tracing: 'tracing',
  agent_tracing: 'AI agent tracing',
};

interface HandoffPromptParts {
  code: ReactNode;
  url: ReactNode;
}

export function getHandoffGuideUrl(): string {
  return `${ConfigStore.get('urlPrefix').replace(/\/$/, '')}/agent-handoff.md`;
}

/**
 * Builds the agent handoff prompt. The parts decide how the guide URL and the handoff
 * code appear, such as a link and a masked code in the preview, or plain text in the
 * copied prompt, so both share one template and their wording can't drift apart.
 */
export function getHandoffPrompt(
  flow: AgentHandoffFlow,
  context: AgentHandoffContext | null,
  {url, code}: HandoffPromptParts
): ReactNode {
  if (flow === AgentHandoffFlow.ADD_FEATURE && context && 'product' in context) {
    return tct(
      'Read and follow [url] verbatim to set up [product]. Your handoff code is [code].',
      {url, code, product: ADD_FEATURE_PRODUCT_LABELS[context.product]}
    );
  }
  return tct('Read and follow [url] verbatim. Your handoff code is [code].', {url, code});
}

/**
 * The prompt text that is copied for the agent.
 */
export function formatHandoffPrompt(
  code: string,
  flow: AgentHandoffFlow,
  context: AgentHandoffContext | null
): string {
  return reactNodeToText(
    getHandoffPrompt(flow, context, {url: getHandoffGuideUrl(), code: `\`${code}\``})
  );
}

/**
 * The install command from the handoff guide, for people who run it in a
 * terminal themselves instead of giving the prompt to an agent. The CLI claims
 * codes against sentry.io unless told otherwise, so other hosts name themselves.
 * The code is a part, so the preview can mask it the way the prompt does.
 */
export function getHandoffInstallCommand(code: ReactNode): ReactNode {
  const urlPrefix = ConfigStore.get('urlPrefix').replace(/\/$/, '');
  const host = urlPrefix === 'https://sentry.io' ? '' : `SENTRY_HOST=${urlPrefix} `;
  return (
    <Fragment>
      {`curl -fsSL https://cli.sentry.dev/install | ${host}SENTRY_HANDOFF=`}
      {code}
      {' bash'}
    </Fragment>
  );
}

/**
 * The install command that is copied for the terminal.
 */
export function formatHandoffInstallCommand(code: string): string {
  return reactNodeToText(getHandoffInstallCommand(code));
}
