import {useCallback, useMemo} from 'react';
import type * as Sentry from '@sentry/react';
import {useStore} from 'zustand';

import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {useAsyncSDKIntegrationStore} from 'sentry/views/app/asyncSDKIntegrationProvider';

export type FeedbackIntegration = NonNullable<ReturnType<typeof Sentry.getFeedback>>;

export type UseFeedbackOptions = Parameters<FeedbackIntegration['createForm']>[0];

/**
 * The integration may be a stand-in that fetches the feedback SDK on first use.
 * `preload` starts that fetch early.
 */
type PreloadableFeedbackIntegration = FeedbackIntegration & {preload?: () => void};

/**
 * Returns a function that starts loading the feedback SDK. Call it when the
 * user shows intent (hover or focus of a feedback trigger) so opening the form
 * is instant.
 */
export function usePreloadFeedback(): () => void {
  const {state} = useAsyncSDKIntegrationStore();
  const feedback = state.Feedback as PreloadableFeedbackIntegration | undefined;

  return useCallback(() => feedback?.preload?.(), [feedback]);
}

export function useFeedbackSDKIntegration(): {
  defaultOptions: NonNullable<UseFeedbackOptions>;
  feedback: FeedbackIntegration | undefined;
} {
  const colorMode = useStore(ConfigStore, state => state.theme);
  const {state} = useAsyncSDKIntegrationStore();

  const feedback = state.Feedback as FeedbackIntegration | undefined;

  const defaultOptions = useMemo((): NonNullable<UseFeedbackOptions> => {
    return {
      colorScheme: colorMode === 'dark' ? ('dark' as const) : ('light' as const),
      submitButtonLabel: t('Send Feedback'),
      messagePlaceholder: t('What did you expect?'),
      formTitle: t('Give Feedback'),
    };
  }, [colorMode]);

  return {feedback, defaultOptions};
}
