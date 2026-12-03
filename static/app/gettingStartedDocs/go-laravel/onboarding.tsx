import type {OnboardingConfig} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';

// TODO: Replace these stubs with the setup from the Laravel Go guide once it exists.
export const onboarding: OnboardingConfig = {
  introduction: () => t('Sentry support for Laravel for Go is in progress.'),
  install: () => [
    {
      type: StepType.INSTALL,
      content: [{type: 'text', text: t('Install instructions are coming soon.')}],
    },
  ],
  configure: () => [
    {
      type: StepType.CONFIGURE,
      content: [{type: 'text', text: t('Configuration instructions are coming soon.')}],
    },
  ],
  verify: () => [
    {
      type: StepType.VERIFY,
      content: [{type: 'text', text: t('Verification instructions are coming soon.')}],
    },
  ],
};
