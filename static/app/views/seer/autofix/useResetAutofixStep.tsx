import {useMemo, useState} from 'react';

import {getAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {
  isLegacyAutofixRun,
  isSingleRunAutofix,
  type AutofixExplorerStep,
  type AutofixSection,
  type useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';

interface UseResetAutofixStepOptions {
  autofix: ReturnType<typeof useExplorerAutofix>;
  section: AutofixSection;
  step: AutofixExplorerStep;
  canReset?: boolean;
  initialShouldShowReset?: boolean;
}

export function useResetAutofixStep({
  autofix,
  canReset,
  initialShouldShowReset = false,
  section,
  step,
}: UseResetAutofixStepOptions) {
  const [shouldShowReset, setShouldShowReset] = useState(initialShouldShowReset);

  const {runState, startStep} = autofix;
  const runId = getAutofixRunId(runState);
  const notProcessing = autofix.runState?.status !== 'processing';
  const noPRs = Object.values(autofix.runState?.repo_pr_states ?? {}).length === 0;
  const noCodingAgents =
    Object.values(autofix.runState?.coding_agents ?? {}).length === 0;
  const defaultCanReset = notProcessing && noPRs && noCodingAgents;

  const isResetEligible =
    !isLegacyAutofixRun(runState) &&
    !isSingleRunAutofix(runState) &&
    (canReset ?? defaultCanReset);

  const handleReset = useMemo(() => {
    return async (userContext?: string) => {
      // Dismiss the reset UI before kicking off the run so it doesn't reappear
      // once the run completes (during processing the loading view takes over).
      const wasShowingReset = shouldShowReset;
      setShouldShowReset(false);
      try {
        await startStep(step, {runId, userContext, insertIndex: section.index});
      } catch {
        // startStep already reports why the request failed. Re-runs also start
        // from buttons outside the prompt, such as the out-of-credits Re-run,
        // so only bring the prompt back if it was open.
        setShouldShowReset(wasShowingReset);
      }
    };
  }, [shouldShowReset, startStep, step, runId, section.index]);

  return {
    canReset:
      // can only reset if reset prompt is not showing
      !shouldShowReset && isResetEligible,
    shouldShowReset,
    setShouldShowReset,
    handleReset,
  };
}
