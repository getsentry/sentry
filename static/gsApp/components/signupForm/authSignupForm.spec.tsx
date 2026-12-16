import {hasSignupForm, type SaasAuthConfig} from './authSignupForm';

const authConfig: SaasAuthConfig = {
  canRegister: false,
  hasNewsletter: false,
  pendingMfa: null,
  serverHostname: 'sentry.example.com',
};

describe('hasSignupForm', () => {
  it('is true when both CAPTCHA keys are configured', () => {
    expect(
      hasSignupForm({
        ...authConfig,
        signupCaptcha: {v2SiteKey: 'v2-key', v3SiteKey: 'v3-key'},
      })
    ).toBe(true);
  });

  it.each([
    undefined,
    null,
    {v2SiteKey: 'v2-key', v3SiteKey: ''},
    {v2SiteKey: '', v3SiteKey: 'v3-key'},
  ])('requires both CAPTCHA keys (%#)', signupCaptcha => {
    expect(hasSignupForm({...authConfig, signupCaptcha})).toBe(false);
  });
});
