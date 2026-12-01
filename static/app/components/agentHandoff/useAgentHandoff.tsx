import {useRef} from 'react';
import {useMutation} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getHandoffPrompt} from './handoffPrompt';
import {AgentHandoffFlow, type AgentHandoffContext} from './types';

function formatPrompt(
  code: string,
  flow: AgentHandoffFlow,
  context: AgentHandoffContext | null
) {
  return getHandoffPrompt(code, flow, context, handoffCode => `\`${handoffCode}\``);
}

interface Handoff {
  code: string;
  expiresAt: string;
  handoffId: string;
}

interface PreparedPrompt {
  code: string;
  handoffId: string;
  text: string;
}

interface HandoffPromptOptions<Flow extends AgentHandoffFlow> {
  context: AgentHandoffContext<Flow>;
  disableIpPinning: boolean;
}

interface PromptContext<
  Flow extends AgentHandoffFlow,
> extends HandoffPromptOptions<Flow> {
  flow: Flow;
  organizationSlug: string;
}

interface CachedHandoff<Flow extends AgentHandoffFlow>
  extends PromptContext<Flow>, Handoff {}

interface CopyPromptOptions {
  disableIpPinning: boolean;
}

const PROMPT_EXPIRATION_BUFFER_MS = 60_000;

function isHandoffStale<Flow extends AgentHandoffFlow>(
  handoff: CachedHandoff<Flow>,
  context: PromptContext<Flow>
) {
  return (
    handoff.organizationSlug !== context.organizationSlug ||
    handoff.flow !== context.flow ||
    !isEqual(handoff.context, context.context) ||
    handoff.disableIpPinning !== context.disableIpPinning ||
    Date.parse(handoff.expiresAt) <= Date.now() + PROMPT_EXPIRATION_BUFFER_MS
  );
}

/**
 * Carries the handoff code so the prompt box can show it when every way to write the
 * clipboard failed, leaving the user to copy the prompt by hand.
 */
class ClipboardBlockedError extends Error {
  readonly code: string;

  constructor(code: string) {
    super(
      t(
        'Unable to copy your agent prompt. Select the prompt above and copy it yourself, or allow clipboard access and try again.'
      )
    );
    this.name = 'ClipboardBlockedError';
    this.code = code;
  }
}

/**
 * The legacy copy command writes through a copy event, so no temporary text field is
 * needed to hold a selection. Some browsers still allow it when the async clipboard API is
 * missing or blocked.
 */
function legacyCopy(text: string): boolean {
  let copied = false;
  const handleCopy = (event: ClipboardEvent) => {
    if (!event.clipboardData) {
      return;
    }
    event.clipboardData.setData('text/plain', text);
    event.preventDefault();
    // The prompt box turns its own copy events into a new copyPrompt call.
    event.stopImmediatePropagation();
    copied = true;
  };

  document.addEventListener('copy', handleCopy, {capture: true});
  try {
    return document.execCommand('copy') && copied;
  } catch {
    return false;
  } finally {
    document.removeEventListener('copy', handleCopy, {capture: true});
  }
}

/**
 * writeText works in browsers that lack ClipboardItem, and the legacy command covers some
 * permission policies that block the async clipboard API.
 */
async function fallbackCopy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return legacyCopy(text);
  }
}

/**
 * Mints short-lived handoff codes and copies a prompt containing them without exposing
 * the code in the UI. Only when the clipboard can't be written does it expose the code, as
 * revealedCode, so the user can copy the prompt by hand. Valid codes are cached until their
 * context changes or they approach expiration, and concurrent copy requests share the same
 * operation. Call copyPrompt directly from the user gesture that authorizes clipboard
 * access.
 */
export function useAgentHandoff<Flow extends AgentHandoffFlow>(
  flow: Flow,
  context: AgentHandoffContext<Flow> | null
) {
  const organization = useOrganization();
  const handoff = useRef<CachedHandoff<Flow> | null>(null);
  const copyOperation = useRef<Promise<string> | null>(null);
  const mutation = useMutation({
    gcTime: 0,
    retry: false,
    mutationFn: (operation: Promise<string>) => operation,
  });

  async function getPrompt(options: HandoffPromptOptions<Flow>): Promise<PreparedPrompt> {
    const promptContext: PromptContext<Flow> = {
      ...options,
      flow,
      organizationSlug: organization.slug,
    };

    const cachedHandoff = handoff.current;
    if (cachedHandoff && !isHandoffStale(cachedHandoff, promptContext)) {
      return {
        code: cachedHandoff.code,
        handoffId: cachedHandoff.handoffId,
        text: formatPrompt(cachedHandoff.code, flow, options.context),
      };
    }

    try {
      const minted = await fetchMutation<Handoff>({
        method: 'POST',
        url: getApiUrl('/organizations/$organizationIdOrSlug/agent-handoff/prompts/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        data: {
          flow,
          context: options.context,
          disableIpPinning: options.disableIpPinning,
        },
      });
      handoff.current = {...minted, ...promptContext};

      return {
        code: minted.code,
        handoffId: minted.handoffId,
        text: formatPrompt(minted.code, flow, options.context),
      };
    } catch {
      throw new Error(t('Unable to create your agent prompt. Try again.'));
    }
  }

  function beginCopy(options: CopyPromptOptions) {
    if (!context) {
      return Promise.reject(new Error(t('Your agent prompt is still being prepared.')));
    }

    const preparedPrompt = getPrompt({...options, context});
    const clipboardPayload = preparedPrompt.then(
      ({text}) => new Blob([text], {type: 'text/plain'})
    );
    let clipboardWrite: Promise<void>;
    try {
      clipboardWrite = navigator.clipboard.write([
        new ClipboardItem({
          'text/plain': clipboardPayload,
        }),
      ]);
    } catch {
      // Insecure contexts and older browsers lack navigator.clipboard or ClipboardItem.
      clipboardWrite = Promise.reject(new Error('Clipboard API unavailable'));
    }

    return Promise.allSettled([preparedPrompt, clipboardPayload, clipboardWrite]).then(
      async ([promptResult, , clipboardResult]) => {
        if (promptResult.status === 'rejected') {
          throw promptResult.reason;
        }

        const {code, handoffId, text} = promptResult.value;
        if (clipboardResult.status === 'rejected' && !(await fallbackCopy(text))) {
          throw new ClipboardBlockedError(code);
        }

        return handoffId;
      }
    );
  }

  function copyPrompt(options: CopyPromptOptions) {
    if (copyOperation.current) {
      return copyOperation.current;
    }

    const operation = mutation.mutateAsync(beginCopy(options));
    copyOperation.current = operation;

    const clearOperation = () => {
      if (copyOperation.current === operation) {
        copyOperation.current = null;
      }
    };
    operation.then(clearOperation, clearOperation);

    return operation;
  }

  return {
    copyPrompt,
    error: mutation.error,
    /**
     * Tied to the mutation error, so a retry or reset hides the code again and it can't
     * drift from the cached handoff.
     */
    revealedCode:
      mutation.error instanceof ClipboardBlockedError ? mutation.error.code : null,
    isPending: mutation.isPending,
    isSuccess: mutation.isSuccess,
    reset: mutation.reset,
  };
}
