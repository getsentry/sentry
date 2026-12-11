import {getOverride} from 'sentry/overrideRegistry';
import type {AuthConfig} from 'sentry/types/auth';

/**
 * Whether the SaaS signup form can create an account. Self-hosted always uses the
 * registration form instead.
 */
export function useHasSignupForm(authConfig: AuthConfig | undefined) {
  const hook = getOverride('react-hook:use-has-signup-form') ?? (() => false);
  return hook(authConfig);
}
