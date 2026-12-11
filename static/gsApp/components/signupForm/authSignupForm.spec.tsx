import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {useHasSignupForm, type SaasAuthConfig} from './authSignupForm';

const authConfig: SaasAuthConfig = {
  canRegister: false,
  hasNewsletter: false,
  pendingMfa: null,
  serverHostname: 'sentry.example.com',
};

describe('useHasSignupForm', () => {
  it('is true when both CAPTCHA keys are configured', () => {
    const {result} = renderHookWithProviders(useHasSignupForm, {
      initialProps: {
        ...authConfig,
        signupCaptcha: {v2SiteKey: 'v2-key', v3SiteKey: 'v3-key'},
      },
    });

    expect(result.current).toBe(true);
  });

  it.each([
    undefined,
    null,
    {v2SiteKey: 'v2-key', v3SiteKey: ''},
    {v2SiteKey: '', v3SiteKey: 'v3-key'},
  ])('requires both CAPTCHA keys (%#)', signupCaptcha => {
    const {result} = renderHookWithProviders(useHasSignupForm, {
      initialProps: {...authConfig, signupCaptcha},
    });

    expect(result.current).toBe(false);
  });
});
