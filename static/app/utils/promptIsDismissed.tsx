import type {PromptData} from 'sentry/actionCreators/prompts';

const MS_PER_DAY = 24 * 60 * 60 * 1000;

/**
 * Given a snoozed unix timestamp in seconds, returns the number of days since
 * the prompt was snoozed.
 *
 * @param snoozedTs Snoozed timestamp
 */
function snoozedDays(snoozedTs: number) {
  return Math.trunc((Date.now() - snoozedTs * 1000) / MS_PER_DAY);
}

export const DEFAULT_SNOOZE_PROMPT_DAYS = 14;
export const promptIsDismissed = (
  prompt: PromptData,
  daysToSnooze: number = DEFAULT_SNOOZE_PROMPT_DAYS
): boolean => {
  if (typeof prompt?.dismissedTime === 'number') {
    return true;
  }

  if (typeof prompt?.snoozedTime === 'number') {
    return snoozedDays(prompt.snoozedTime) < daysToSnooze;
  }

  return false;
};
