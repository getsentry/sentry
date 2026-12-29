import type {ComponentProps} from 'react';

import type {AuthConfig} from 'sentry/types/auth';

import {SignupForm, type SignupCaptcha} from './signupForm';

/**
 * The getsentry login context adds `signupCaptcha` to the auth config.
 */
export type SaasAuthConfig = AuthConfig & {signupCaptcha?: SignupCaptcha | null};

type AuthSignupFormProps = Omit<ComponentProps<typeof SignupForm>, 'signupCaptcha'> & {
  authConfig: SaasAuthConfig;
};

function getSignupCaptcha(authConfig: SaasAuthConfig | undefined) {
  const captcha = authConfig?.signupCaptcha;
  return captcha?.v2SiteKey && captcha.v3SiteKey ? captcha : null;
}

export function hasSignupForm(authConfig: SaasAuthConfig | undefined) {
  return getSignupCaptcha(authConfig) !== null;
}

export function AuthSignupForm({authConfig, ...props}: AuthSignupFormProps) {
  const signupCaptcha = getSignupCaptcha(authConfig);
  return signupCaptcha ? <SignupForm {...props} signupCaptcha={signupCaptcha} /> : null;
}
