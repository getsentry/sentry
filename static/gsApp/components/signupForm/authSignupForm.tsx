import type {ComponentProps} from 'react';

import type {AuthConfig} from 'sentry/types/auth';

import {SignupForm, type SignupCaptcha} from './signupForm';

/**
 * The getsentry login context adds `signupCaptcha` to the auth config.
 */
export type SaasAuthConfig = AuthConfig & {signupCaptcha?: SignupCaptcha | null};

type AuthSignupFormProps = Omit<ComponentProps<typeof SignupForm>, 'signupCaptcha'> & {
  authConfig: AuthConfig;
};

function getSignupCaptcha(authConfig: AuthConfig | undefined) {
  const captcha = (authConfig as SaasAuthConfig | undefined)?.signupCaptcha;
  return captcha?.v2SiteKey && captcha.v3SiteKey ? captcha : null;
}

export function useHasSignupForm(authConfig: AuthConfig | undefined) {
  return getSignupCaptcha(authConfig) !== null;
}

export function AuthSignupForm({authConfig, ...props}: AuthSignupFormProps) {
  const signupCaptcha = getSignupCaptcha(authConfig);
  return signupCaptcha ? <SignupForm {...props} signupCaptcha={signupCaptcha} /> : null;
}
