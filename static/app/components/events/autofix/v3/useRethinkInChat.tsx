import {useCallback} from 'react';

import type {AutofixExplorerStep} from 'sentry/components/events/autofix/useExplorerAutofix';
import {STEP_LABELS} from 'sentry/components/seer/markdown/embeds/components/autofix';
import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';
import {hasAutofixPage} from 'sentry/views/issueDetails/autofix/utils';
import {useAddContextChip} from 'sentry/views/seerExplorer/hooks/useContextChips';

interface UseRethinkInChatOptions {
  step: AutofixExplorerStep;
}

/**
 * On the Autofix page, asking for changes to a step opens Seer Agent with that
 * step attached to the composer draft, so the reader writes what to change in
 * the chat instead of a one-shot textarea. The chip joins the reader's own chat
 * on screen or starts a new one; it never opens the Autofix run, whose
 * transcript is Autofix's internal working. Returns undefined where that isn't
 * available, and callers keep their textarea.
 */
export function useRethinkInChat({
  step,
}: UseRethinkInChatOptions): (() => void) | undefined {
  const organization = useOrganization();
  const addContextChip = useAddContextChip();
  const askSeer = useCallback(
    () =>
      addContextChip?.({
        type: 'autofix-step',
        id: step,
        step,
        title: STEP_LABELS[step],
        // The step's node on the page carries its content.
        data: {autofixStep: step},
      }),
    [addContextChip, step]
  );

  const isAvailable =
    addContextChip !== undefined &&
    hasAutofixPage(organization) &&
    organization.features.includes('seer-explorer-chat-prompts') &&
    isSeerExplorerEnabled(organization);

  return isAvailable ? askSeer : undefined;
}
