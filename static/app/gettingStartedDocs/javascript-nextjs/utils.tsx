import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {getWizardSnippet} from 'sentry/utils/gettingStartedDocs/wizardSnippet';

export function getInstallSnippet({organization, project}: DocsParams) {
  return getWizardSnippet('nextjs', {organization, project});
}
