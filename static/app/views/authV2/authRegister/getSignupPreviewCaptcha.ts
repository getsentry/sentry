import {getOverride} from 'sentry/overrideRegistry';
import type {SignupCaptcha} from 'sentry/types/auth';

export function getSignupPreviewCaptcha(captcha: SignupCaptcha | null | undefined) {
  if (captcha?.v2SiteKey && captcha.v3SiteKey && getOverride('component:signup-form')) {
    return captcha;
  }

  return null;
}
