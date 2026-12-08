import {useEffect} from 'react';
import {useQueryClient} from '@tanstack/react-query';

import {useAutofixCreditCheck} from 'sentry/components/events/autofix/autofixCredits';
import {SINGLE_RUN_FEATURE_ID} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  seerCreditCheckApiOptions,
  useSeerCreditCheck,
} from 'sentry/utils/seer/useSeerCreditCheck';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {useSeerExplorer} from './useSeerExplorer';

type SeerExplorerState = ReturnType<typeof useSeerExplorer>;

interface UseChatCreditCheckOptions {
  /**
   * Whether the composer is up. Nothing is checked otherwise.
   */
  enabled: boolean;
  featureId: SeerExplorerState['featureId'];
  isRestartPending: boolean;
  requestError: SeerExplorerState['requestError'];
  sessionData: SeerExplorerState['sessionData'];
}

/**
 * Whether the organization can afford what the composer would send: a chat
 * message, or a new run when a restart is pending.
 */
export function useChatCreditCheck({
  enabled,
  featureId,
  isRestartPending,
  requestError,
  sessionData,
}: UseChatCreditCheckOptions) {
  const organization = useOrganization();
  const queryClient = useQueryClient();

  // Chat state does not expose attribution, so a single-run reply isn't checked
  // here. The send endpoint checks it against the run's saved feature.
  const canCheckChat = featureId !== SINGLE_RUN_FEATURE_ID;
  const chatCheck = useSeerCreditCheck('agent_chat_message', {
    enabled: enabled && !isRestartPending && canCheckChat,
  });
  const restartCheck = useAutofixCreditCheck('root_cause', {
    enabled: enabled && isRestartPending,
  });
  const check = isRestartPending ? restartCheck : chatCheck;

  const refusal = requestError?.isOutOfCredits ? requestError : null;
  const isRunOutOfCredits = sessionData?.failure_reason === 'out_of_credits';
  // Seer stopped a reply, or the backend refused a send, for credits. Recheck so
  // the notice shows and sending is disabled. Every refused send rechecks, since
  // an earlier recheck may have failed open or the balance may have moved since.
  useEffect(() => {
    if (refusal || isRunOutOfCredits) {
      queryClient.invalidateQueries({
        queryKey: seerCreditCheckApiOptions(organization, 'agent_chat_message').queryKey,
      });
    }
  }, [refusal, isRunOutOfCredits, organization, queryClient]);

  // Without a check, the refusal or stop is the only sign the org is out of credits.
  const isUnchecked =
    !isRestartPending && !canCheckChat && (refusal !== null || isRunOutOfCredits);

  return {
    hasEnoughCredits: check.hasEnoughCredits,
    hasCheckedSinceMount: check.hasCheckedSinceMount,
    showOutOfCreditsNotice: !check.hasEnoughCredits || isUnchecked,
    chatDenialReason: isUnchecked
      ? refusal
        ? (refusal.creditDenialReason ?? null)
        : (sessionData?.credit_denial_reason ?? null)
      : check.denialReason,
  };
}
