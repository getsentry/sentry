import Cookies from 'js-cookie';

import {getOverride} from 'sentry/overrideRegistry';
import type {SignupCaptcha} from 'sentry/types/auth';

export function getSignupPreviewCaptcha(captcha: SignupCaptcha | null | undefined) {
  if (
    captcha?.v2SiteKey &&
    captcha.v3SiteKey &&
    Cookies.get('sentry-signup-preview') === '1' &&
    getOverride('component:signup-form')
  ) {
    return captcha;
  }

  return null;
}
