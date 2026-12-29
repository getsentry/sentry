import type {OnboardingConfig} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t, tct} from 'sentry/locale';

import {CLIENT_CONFIG_FILE} from './onboarding';

export const feedback: OnboardingConfig = {
  install: () => [],
  configure: params => [
    {
      title: t('Add the User Feedback Widget'),
      content: [
        {
          type: 'text',
          text: tct(
            'Add [code:Sentry.feedbackIntegration()] alongside your existing integrations in the client-side [code:Sentry.init] call.',
            {code: <code />}
          ),
        },
        {
          type: 'code',
          filename: CLIENT_CONFIG_FILE,
          language: 'typescript',
          code: `import * as Sentry from "@sentry/tanstackstart-react";

Sentry.init({
  dsn: "${params.dsn.public}",
  integrations: [Sentry.feedbackIntegration()],
});`,
        },
        {
          type: 'text',
          text: t(
            'Use the feedback button in your app to send a test report, then find it in Issues → Feedback.'
          ),
        },
      ],
    },
  ],
  verify: () => [],
};
