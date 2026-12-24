import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {crashReport} from 'sentry/gettingStartedDocs/go/crashReport';

import {onboarding} from './onboarding';

export const docs: Docs = {
  onboarding,
  crashReportOnboarding: crashReport({
    docsLink:
      'https://docs.sentry.io/platforms/go/user-feedback/configuration/#crash-report-modal',
  }),
};
