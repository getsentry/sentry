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
  /**
   * Whether the snippet is for a self-hosted Sentry instance, which adds a
   * login to that instance before the wizard.
   */
  isSelfHosted?: boolean;
  organization?: Pick<Organization, 'slug'>;
  project?: Pick<Project, 'slug'>;
  /**
   * URL of the self-hosted Sentry instance to log in to, such as
   * `https://sentry.example.com`.
   */
  urlPrefix?: string;
}

/**
 * The arguments of `sentry wizard` for `integration`, such as
 * `my-org/my-project nextjs`. The org and project come first so the wizard
 * skips its project picker; a missing one is left empty (`my-org/`).
 */
function getWizardArgs(
  integration: WizardIntegration,
  {organization, project}: WizardTarget
) {
  if (!organization?.slug && !project?.slug) {
    return integration;
  }
  return `${organization?.slug ?? ''}/${project?.slug ?? ''} ${integration}`;
}

/**
 * The lines that run the setup wizard for `integration`, where `cli` is how
 * the shell calls the Sentry CLI, such as `sentry` or `npx sentry@latest`.
 * A self-hosted instance gets a login to it first, as the wizard uses
 * sentry.io without one.
 */
export function getWizardCommands(
  cli: string,
  integration: WizardIntegration,
  target: WizardTarget
) {
  const wizard = `${cli} wizard ${getWizardArgs(integration, target)}`;
  if (!target.isSelfHosted || !target.urlPrefix) {
    return wizard;
  }
  return `# Self-hosted Sentry: log in to your instance first, see https://cli.sentry.dev/self-hosted/
${cli} auth login --url ${target.urlPrefix}
${wizard}`;
}

/**
 * The lines that run the setup wizard for `integration` through `npx`, with
 * no installed Sentry CLI.
 */
export function getWizardSnippet(integration: WizardIntegration, target: WizardTarget) {
  return getWizardCommands('npx sentry@latest', integration, target);
}
