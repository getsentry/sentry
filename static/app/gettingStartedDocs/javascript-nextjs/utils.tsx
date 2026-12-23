import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {getWizardSnippet} from 'sentry/utils/gettingStartedDocs/wizardSnippet';

export function getInstallSnippet(params: DocsParams) {
  return getWizardSnippet('nextjs', params);
}
