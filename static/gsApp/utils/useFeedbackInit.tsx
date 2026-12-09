import {useEffect} from 'react';
import {useTheme} from '@emotion/react';
import type {feedbackIntegration} from '@sentry/react';
import {addIntegration, getClient} from '@sentry/react';

import {useAsyncSDKIntegrationStore} from 'sentry/views/app/asyncSDKIntegrationProvider';

type FeedbackIntegration = ReturnType<typeof feedbackIntegration>;
type FeedbackWidget = ReturnType<FeedbackIntegration['createWidget']>;

/**
 * The parts of the feedback integration the app uses. The widget is created
 * once the SDK has loaded, so only removing it is supported.
 */
type LazyFeedbackIntegration = Pick<FeedbackIntegration, 'name' | 'createForm'> & {
  createWidget: (
    ...args: Parameters<FeedbackIntegration['createWidget']>
  ) => Pick<FeedbackWidget, 'removeFromDom'>;
  /**
   * Starts fetching the SDK. Feedback triggers call this on hover and focus.
   */
  preload: () => void;
};

let feedbackPromise: Promise<FeedbackIntegration> | undefined;
let formWhileLoading: ReturnType<FeedbackIntegration['createForm']> | undefined;

function loadFeedback(): Promise<FeedbackIntegration> {
  feedbackPromise ??= import('getsentry/utils/feedbackIntegration')
    .then(({feedbackIntegration: createFeedbackIntegration}) => {
      const existing = getClient()?.getIntegrationByName<FeedbackIntegration>('Feedback');
      if (existing) {
        return existing;
      }

      const feedback = createFeedbackIntegration({
        useSentryUser: {email: 'email', name: 'name'},
        autoInject: false,
        showEmail: false,
        showName: false,
      });
      addIntegration(feedback);
      return feedback;
    })
    .catch(error => {
      // Let the next attempt fetch the chunk again
      feedbackPromise = undefined;
      throw error;
    });

  return feedbackPromise;
}

// Stands in for the feedback SDK (preact, the form and the screenshot editor),
// which is only fetched once a form or widget is asked for.
const lazyFeedback: LazyFeedbackIntegration = {
  name: 'Feedback',
  preload() {
    // A failed preload is retried by createForm
    loadFeedback().catch(() => {});
  },
  createForm(options) {
    // Clicking again while the SDK is still downloading must not build a second
    // dialog, the caller only keeps track of (and cleans up) the last one.
    formWhileLoading ??= loadFeedback()
      .then(feedback => feedback.createForm(options))
      .finally(() => {
        formWhileLoading = undefined;
      });
    return formWhileLoading;
  },
  createWidget(options) {
    let removed = false;
    let widget: FeedbackWidget | undefined;

    loadFeedback().then(
      feedback => {
        if (!removed) {
          widget = feedback.createWidget(options);
        }
      },
      () => {}
    );

    return {
      removeFromDom() {
        removed = true;
        widget?.removeFromDom();
      },
    };
  },
};

/**
 * Add Feedback integration here as feedback is for Sentry employees, it
 * doesn't make sense to have it for self-hosted.
 */
export function useFeedbackInit() {
  const {setState} = useAsyncSDKIntegrationStore();
  const theme = useTheme();

  useEffect(() => {
    setState(prev => ({...prev, Feedback: lazyFeedback}));
  }, [setState]);

  useEffect(() => {
    const styleElement = document.createElement('style');
    styleElement.textContent = `
      #sentry-feedback {
        --foreground: ${theme.tokens.content.primary};
        --background: ${theme.tokens.background.primary};
        --accent-foreground: ${theme.tokens.content.onVibrant.light};
        --accent-background: ${theme.tokens.background.accent.vibrant};
        --success-color: ${theme.tokens.content.success};
        --error-color: ${theme.tokens.content.danger};
        --outline: 1px auto ${theme.tokens.border.accent.vibrant};
        --interactive-filter: brightness(${theme.type === 'dark' ? '110%' : '95%'});
        --border: 1px solid ${theme.tokens.border.primary};
        --button-border-radius: ${theme.form.md.borderRadius};
        --button-primary-border-radius: ${theme.form.md.borderRadius};
        --input-border-radius: ${theme.form.md.borderRadius};
      }
    `;
    document.head.appendChild(styleElement);

    return () => {
      document.head.removeChild(styleElement);
    };
  }, [theme]);
}
