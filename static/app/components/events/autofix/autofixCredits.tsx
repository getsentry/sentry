import {
  SeerOutOfCreditsCta,
  type SeerOutOfCreditsReason,
} from 'sentry/components/seer/outOfCredits/seerOutOfCreditsCta';
import {defined} from 'sentry/utils/defined';
import {
  useSeerCreditCheck,
  type SeerCreditOperation,
} from 'sentry/utils/seer/useSeerCreditCheck';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getAutofixNextStep, type AutofixNextStep} from './getAutofixNextStep';
import {hasCreatedPullRequests} from './pullRequests';
import {
  getAutofixArtifactFromSection,
  hasSingleRunOutOfCreditsRetry,
  isPullRequestsSection,
  isSingleRunAutofix,
  type AutofixSection,
  type ExplorerAutofixState,
} from './useExplorerAutofix';

/**
 * A billable autofix action: a step, opening a PR, or iterating on one.
 */
export type AutofixAction = AutofixNextStep['action'];

const AUTOFIX_CREDIT_OPERATIONS: Record<AutofixAction, SeerCreditOperation> = {
  root_cause: 'autofix_root_cause',
  solution: 'autofix_solution',
  code_changes: 'autofix_code_changes',
  create_pr: 'autofix_open_pr',
  pr_iteration: 'autofix_pr_iteration',
};

interface AutofixCreditCheckOptions {
  billingFeature?: number | null;
  enabled?: boolean;
  isSingleRunReply?: boolean;
}

/**
 * Whether the organization can afford the autofix action a surface is about to
 * offer. Without an action nothing is offered, so nothing is checked.
 */
export function useAutofixCreditCheck(
  action: AutofixAction | null | undefined,
  {
    billingFeature,
    enabled = true,
    isSingleRunReply = false,
  }: AutofixCreditCheckOptions = {}
) {
  const organization = useOrganization();
  // The endpoint's default prices new runs as web Autofix. For an existing
  // run with null or UNSPECIFIED attribution, let the backend use its fallback.
  const isUnattributed = billingFeature === null || billingFeature === 0;
  const startsSingleRunWithCode =
    action === 'root_cause' &&
    billingFeature === undefined &&
    organization.features.includes('autofix-single-run') &&
    organization.enableSeerCoding !== false;
  const creditCheck = useSeerCreditCheck(
    isSingleRunReply
      ? 'autofix_single_run_reply'
      : startsSingleRunWithCode
        ? 'autofix_single_run'
        : AUTOFIX_CREDIT_OPERATIONS[action ?? 'root_cause'],
    {
      billingFeature: isUnattributed ? undefined : billingFeature,
      enabled: enabled && defined(action) && !isUnattributed,
    }
  );

  return {
    ...creditCheck,
    /**
     * Whether a trigger for the action has to stay disabled for credits: until
     * this mount's check answers, so it is never clickable before the answer
     * arrives, and once the organization can't afford it. A cached answer from
     * an earlier mount doesn't count, since credits can run out in between.
     */
    disabled: !creditCheck.hasCheckedSinceMount || !creditCheck.hasEnoughCredits,
  };
}

/**
 * Whether an autofix trigger has to stay disabled for credits. See `disabled`
 * on `useAutofixCreditCheck`.
 */
export function useAutofixCreditsDisabled(
  action: AutofixAction | null | undefined,
  options?: AutofixCreditCheckOptions
): boolean {
  return useAutofixCreditCheck(action, options).disabled;
}

interface GetAutofixContinueActionOptions {
  isPolling: boolean;
  runState: ExplorerAutofixState | null;
  sections: AutofixSection[];
}

/**
 * The billable action a run with results would take next: what its next-step
 * prompt offers, or the retry of a step or PR create that failed. Null while a
 * step is running or waiting on the reader, since nothing is offered then.
 */
export function getAutofixContinueAction({
  isPolling,
  runState,
  sections,
}: GetAutofixContinueActionOptions): AutofixAction | null {
  const section = sections.at(-1);
  const nextStep = getAutofixNextStep({sections, runState});

  if (!defined(section)) {
    return null;
  }

  // A single run offers no next step; its follow-ups go through the chat. One
  // that stopped for credits is retried from its card with a new run, which
  // starts at the root cause, even after a PR opened from its partial fix. Its
  // PR and coding agent sections come after the one it stopped in, so every
  // section is checked, not just the last. Otherwise, like a multi-step run's,
  // an open PR takes feedback even while a run is going.
  if (isSingleRunAutofix(runState)) {
    if (sections.some(stopped => hasSingleRunOutOfCreditsRetry(stopped, runState))) {
      return 'root_cause';
    }
    return hasCreatedPullRequests(runState?.repo_pr_states) ? 'pr_iteration' : null;
  }

  // An open PR takes feedback even while a run is going, and a failed create is
  // retried with another create.
  if (isPullRequestsSection(section)) {
    if (!defined(nextStep)) {
      return 'create_pr';
    }
    return 'pr_iteration';
  }

  if (!defined(nextStep) || isPolling || runState?.status === 'awaiting_user_input') {
    return null;
  }

  // A finished step with nothing to show has no next step to offer either.
  if (
    section.status === 'completed' &&
    !defined(getAutofixArtifactFromSection(section))
  ) {
    return null;
  }

  return nextStep.action;
}

interface AutofixOutOfCreditsAlertProps {
  /**
   * The action the surface offers next. Nothing is checked without one.
   */
  action: AutofixAction | null;
  reason: SeerOutOfCreditsReason;
  billingFeature?: number | null;
}

/**
 * The single out-of-credits alert for a surface that shows a whole run. It
 * waits for the check to say the organization is short, so it never flashes up
 * for an org that can pay.
 */
export function AutofixOutOfCreditsAlert({
  action,
  billingFeature,
  reason,
}: AutofixOutOfCreditsAlertProps) {
  const {hasEnoughCredits, denialReason} = useAutofixCreditCheck(action, {
    billingFeature,
  });

  if (hasEnoughCredits) {
    return null;
  }

  return <SeerOutOfCreditsCta reason={reason} denialReason={denialReason} />;
}
