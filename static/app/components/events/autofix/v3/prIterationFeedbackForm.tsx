import {useRef, useState} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconClose} from '@sentry/icons/close';
import {IconReturn} from '@sentry/icons/return';

import {Button} from '@sentry/scraps/button';
import {InputGroup} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {useAutofixCreditCheck} from 'sentry/components/events/autofix/autofixCredits';
import {AUTOFIX_USER_CONTEXT_MAX_LENGTH} from 'sentry/components/events/autofix/types';
import {
  isOutOfCreditsError,
  isPrIterationPaused,
  type useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {getPrIterationRefusedTooltip} from 'sentry/components/seer/outOfCredits/messages';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SeerExplorerRunId} from 'sentry/views/seerExplorer/types';

export const PR_ITERATION_PAUSED_TOOLTIP = t(
  'PR iteration has been stopped for this Autofix run'
);

interface PrIterationFeedbackFormProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  groupId: string;
  onClose?: () => void;
  referrer?: string;
  /** The latest iteration stopped partway, and the form continues it. */
  resumesStoppedIteration?: boolean;
  runId?: SeerExplorerRunId;
}

export function PrIterationFeedbackForm({
  autofix,
  groupId,
  runId,
  referrer,
  resumesStoppedIteration,
  onClose,
}: PrIterationFeedbackFormProps) {
  const organization = useOrganization();
  const {startStep} = autofix;
  const isPaused = isPrIterationPaused(autofix.runState);
  // Each submit starts another billable PR iteration, so the form is held while
  // the org can't afford one.
  const creditCheck = useAutofixCreditCheck('pr_iteration', {
    billingFeature: autofix.runState?.billing_feature,
  });
  const disabled = creditCheck.disabled || isPaused;
  // Seer still has the stopped iteration's feedback, so telling it to continue is enough.
  const [feedback, setFeedback] = useState(
    resumesStoppedIteration ? t('Continue where you left off.') : ''
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const submitButtonRef = useRef<HTMLButtonElement>(null);

  const prompt = resumesStoppedIteration
    ? t('Seer can pick up where it stopped. Add anything else you want it to do.')
    : t('Anything else you want to see on your PR?');
  const placeholder = resumesStoppedIteration
    ? t(
        'Tell Seer to continue, or add anything else you want it to do. Hit ENTER to submit.'
      )
    : t(
        'Give Seer additional context to improve your pull request and make changes to your code. Hit ENTER to submit.'
      );
  // A disabled control fires no pointer events, so the tooltip hangs off the
  // wrapper element rather than the control itself. A paused run takes no
  // feedback whatever the org's credits.
  let disabledTooltip: string | undefined;
  if (isPaused) {
    disabledTooltip = PR_ITERATION_PAUSED_TOOLTIP;
  } else if (creditCheck.hasCheckedSinceMount && !creditCheck.hasEnoughCredits) {
    disabledTooltip = getPrIterationRefusedTooltip(creditCheck.denialReason);
  }

  const handleSubmit = async () => {
    // Also guards the Enter hotkey, which clicks the button directly.
    if (disabled || !feedback.trim()) {
      return;
    }
    // Briefly show the loader while the request is in flight to guard against a
    // double submit. Feedback submitted while a run is in progress is queued for
    // the next iteration rather than dropped, so this form stays usable mid-run.
    setIsSubmitting(true);
    try {
      await startStep('pr_iteration', {runId, userContext: feedback});
    } catch (e) {
      // startStep already reports why the request failed.
      setIsSubmitting(false);
      // Feedback refused for credits waits on the queue and runs later, so sending it
      // again would queue it twice.
      if (isOutOfCreditsError(e)) {
        setFeedback('');
        onClose?.();
      }
      return;
    }
    trackAnalytics('autofix.pr_iteration.feedback', {
      organization,
      group_id: groupId,
      mode: 'explorer',
      referrer,
    });
    // Clear the input and reset the busy state so further feedback can be queued
    // while the run continues. Callers that render this inline (e.g. the code
    // changes card) pass an onClose to dismiss the form after submitting.
    setFeedback('');
    setIsSubmitting(false);
    onClose?.();
  };

  return (
    <Stack gap="xl">
      <Text>{prompt}</Text>
      <Tooltip
        title={disabledTooltip}
        disabled={!disabledTooltip}
        containerDisplayMode="block"
      >
        <InputGroup>
          <InputGroup.TextArea
            autosize
            rows={2}
            maxLength={AUTOFIX_USER_CONTEXT_MAX_LENGTH}
            placeholder={placeholder}
            value={feedback}
            disabled={disabled || isSubmitting}
            onChange={event => setFeedback(event.target.value)}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) {
                return;
              }
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                // Simulate a real click on the submit button (matching the Ask Seer
                // hotkey behavior) so the press goes through the button itself.
                submitButtonRef.current?.click();
              }
            }}
          />
          <InputGroup.TrailingItems style={{alignItems: 'flex-start', top: 12}}>
            <IconReturn variant="muted" />
          </InputGroup.TrailingItems>
        </InputGroup>
      </Tooltip>
      <Flex gap="md" align="center">
        {onClose && (
          <Button aria-label={t('Close')} icon={<IconClose />} onClick={onClose} />
        )}
        <Tooltip title={disabledTooltip} disabled={!disabledTooltip}>
          <Button
            ref={submitButtonRef}
            icon={isSubmitting ? undefined : <IconArrow size="md" direction="right" />}
            disabled={disabled || isSubmitting || !feedback.trim()}
            onClick={handleSubmit}
          >
            {isSubmitting ? t('Submitting feedback') : t('Submit')}
          </Button>
        </Tooltip>
      </Flex>
    </Stack>
  );
}
