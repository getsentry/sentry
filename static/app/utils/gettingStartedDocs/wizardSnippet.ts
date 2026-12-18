import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';

/** A `sentry wizard` integration that the onboarding docs link to. */
type WizardIntegration =
  | 'android'
  | 'flutter'
  | 'ios'
  | 'nextjs'
  | 'nuxt'
  | 'react-native'
  | 'react-router'
  | 'remix'
  | 'sourcemaps'
  | 'sveltekit';

interface WizardTarget {
  organization?: Pick<Organization, 'slug'>;
  project?: Pick<Project, 'slug'>;
}

/**
 * The arguments of `sentry wizard` for `integration`, such as
 * `my-org/my-project nextjs`. The org and project come first so the wizard
 * skips its project picker; a missing one is left empty (`my-org/`).
 */
export function getWizardArgs(
  integration: WizardIntegration,
  {organization, project}: WizardTarget
) {
  if (!organization?.slug && !project?.slug) {
    return integration;
  }
  return `${organization?.slug ?? ''}/${project?.slug ?? ''} ${integration}`;
}

/**
 * The command that runs the setup wizard of the Sentry CLI for `integration`.
 */
export function getWizardSnippet(integration: WizardIntegration, target: WizardTarget) {
  return `npx sentry@latest wizard ${getWizardArgs(integration, target)}`;
}
