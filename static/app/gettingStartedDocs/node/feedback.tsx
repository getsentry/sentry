import type {OnboardingConfig} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';

import {getImport} from './utils';

export function getNodeFeedbackOnboarding(
  packageName: `@sentry/${string}` = '@sentry/node'
): OnboardingConfig {
  return {
    install: () => [],
    configure: () => [
      {
        type: StepType.CONFIGURE,
        title: t('Send feedback from your server'),
        content: [
          {
            type: 'text',
            text: t(
              'Run this once after initializing Sentry. In your form handler, replace the example text with the submitted message.'
            ),
          },
          {
            type: 'code',
            language: 'javascript',
            code: `${getImport(packageName, 'esm-only').join('\n')}

Sentry.captureFeedback({message: "The search filters reset when I go back."});`,
          },
          {
            type: 'text',
            text: t('Find your test report in Issues → Feedback for this project.'),
          },
        ],
      },
    ],
    verify: () => [],
  };
}
