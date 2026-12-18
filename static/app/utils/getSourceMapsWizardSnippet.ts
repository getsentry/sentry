import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {getWizardSnippet} from 'sentry/utils/gettingStartedDocs/wizardSnippet';

/**
 * Generate the source maps wizard command with organization and project slugs
 */
export function getSourceMapsWizardSnippet({
  organization,
  project,
}: Partial<Pick<DocsParams, 'organization' | 'project'>>) {
  return getWizardSnippet('sourcemaps', {organization, project});
}
