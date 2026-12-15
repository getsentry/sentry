import {Fragment, type ReactNode} from 'react';

import {reactNodeToText} from 'sentry/components/onboarding/utils/stepsToMarkdown';
import {tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {useExperiment} from 'sentry/utils/useExperiment';

import {AgentHandoffFlow, type AgentHandoffContext} from './types';

interface HandoffPromptParts {
  code: ReactNode;
  /**
   * Put the code in the guide URL, whose installers then claim it, instead of asking
   * the agent to carry the code into the setup command.
   */
  codeInUrl: boolean;
  url: ReactNode;
}

/**
 * Whether the organization gets the prompt with the handoff code in the guide URL.
 * Report exposure only where the prompt is rendered.
 */
export function useCodeInGuideUrl({reportExposure}: {reportExposure: boolean}) {
  return useExperiment({
    feature: 'agent-handoff-code-in-guide-url-experiment',
    reportExposure,
  }).inExperiment;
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
  {url, code, codeInUrl}: HandoffPromptParts
): ReactNode {
  const product =
    flow === AgentHandoffFlow.ADD_FEATURE && context && 'product' in context
      ? context.product
      : null;

  if (codeInUrl) {
    const guide = (
      <Fragment>
        {url}?code={code}
      </Fragment>
    );
    if (product) {
      return tct('Read and follow [guide] verbatim to set up [product].', {
        guide,
        product,
      });
    }
    return tct('Read and follow [guide] verbatim.', {guide});
  }

  if (product) {
    return tct(
      'Read and follow [url] verbatim to set up [product]. Your handoff code is [code].',
      {url, code, product}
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
  context: AgentHandoffContext | null,
  codeInUrl: boolean
): string {
  return reactNodeToText(
    getHandoffPrompt(flow, context, {
      url: getHandoffGuideUrl(),
      code: codeInUrl ? code : `\`${code}\``,
      codeInUrl,
    })
  );
}
