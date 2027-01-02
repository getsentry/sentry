import {useState} from 'react';

import {useTimeout} from 'sentry/utils/useTimeout';

import {AgentHandoffFlow, type AgentHandoffContext} from './types';
import {useAgentHandoff} from './useAgentHandoff';

const COPIED_FEEDBACK_MS = 2000;

interface UseHandoffPromptCopyOptions<Flow extends AgentHandoffFlow> {
  context: AgentHandoffContext<Flow> | null;
  flow: Flow;
  onCopySuccess?: (handoffId: string) => void;
}

export function useHandoffPromptCopy<Flow extends AgentHandoffFlow>({
  flow,
  context,
  onCopySuccess,
}: UseHandoffPromptCopyOptions<Flow>) {
  const handoff = useAgentHandoff(flow, context);
  const [isCopied, setIsCopied] = useState(false);
  const copiedTimeout = useTimeout({
    timeMs: COPIED_FEEDBACK_MS,
    onTimeout: () => setIsCopied(false),
  });
  // Minting the code is near-instant, so a busy or disabled state while it runs
  // only flashes. copyPrompt ignores clicks until the request settles.
  const copyDisabled = !context;

  function copyPrompt() {
    if (handoff.isPending) {
      return;
    }
    void handoff
      .copyPrompt()
      .then(handoffId => {
        setIsCopied(true);
        copiedTimeout.start();
        onCopySuccess?.(handoffId);
      })
      .catch(() => null);
  }

  return {copyPrompt, copyDisabled, handoff, isCopied};
}
