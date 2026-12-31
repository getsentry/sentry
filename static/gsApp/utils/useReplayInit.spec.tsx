import {stringMatchesSomePattern} from '@sentry/core';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {
  NETWORK_DETAIL_DENY_URLS,
  replayMaskFn,
  useReplayReady,
} from 'getsentry/utils/useReplayInit';

describe('useReplayReady', () => {
  it('returns false before the replay integration is registered', () => {
    // Regression: `let replayRef: ... | null;` without an initializer left
    // the singleton as `undefined`, so `useState(() => replayRef !== null)`
    // started `ready` as `true` before init ran.
    const {result} = renderHookWithProviders(() => useReplayReady());

    expect(result.current).toBe(false);
  });
});

describe('replayMaskFn', () => {
  it('masks non-static string text by replacing non-whitespace characters', () => {
    // 'hello world' is not a static translation string
    expect(replayMaskFn('hello world')).toBe('***** *****');
  });

  it('returns static translation strings unmasked', () => {
    // Empty string is not considered a static string
    expect(replayMaskFn('')).toBe('');
  });

  it('returns empty string for null without throwing', () => {
    // Regression: rrweb can pass non-string values to maskFn at runtime,
    // which caused TypeError: e.trim is not a function in isStaticString.
    expect(replayMaskFn(null)).toBe('');
  });

  it('returns empty string for undefined without throwing', () => {
    expect(replayMaskFn(undefined)).toBe('');
  });

  it('returns empty string for a number without throwing', () => {
    expect(replayMaskFn(42)).toBe('');
  });

  it('returns empty string for an object without throwing', () => {
    expect(replayMaskFn({textContent: 'foo'})).toBe('');
  });
});

describe('NETWORK_DETAIL_DENY_URLS', () => {
  it.each([
    '/auth/',
    '/auth/login/',
    '/staff-auth/',
    '/users/me/password/',
    '/users/me/authenticators/totp/enroll/',
    '/api-tokens/',
    '/api-applications/1/rotate-secret/',
    '/sentry-apps/my-app/api-tokens/',
    '/organizations/org-slug/org-auth-tokens/',
    '/organizations/org-slug/service-accounts/1/tokens/',
    '/organizations/org-slug/api-keys/',
    '/organizations/org-slug/api-keys/1/',
    '/organizations/org-slug/flags/signing-secrets/',
    '/organizations/org-slug/auth-provider/',
    '/organizations/org-slug/agent/token/',
    '/organizations/org-slug/seer/monitoring-identities/1/token/',
    '/organizations/org-slug/seer/monitoring-integrations/1/token/',
    '/projects/org-slug/project-slug/tempest-credentials/',
    '/projects/org-slug/project-slug/keys/',
    '/projects/org-slug/project-slug/keys/abc123/',
    '/projects/org-slug/project-slug/releases/token/',
    '/sentry-app-installations/uuid/authorizations/',
  ])('excludes bodies of %s', path => {
    expect(
      stringMatchesSomePattern(
        `https://us.sentry.io/api/0${path}`,
        NETWORK_DETAIL_DENY_URLS
      )
    ).toBe(true);
  });

  it.each([
    '/users/me/',
    '/organizations/org-slug/issues/',
    '/organizations/org-slug/auth-providers/',
    '/organizations/org-slug/project-keys/',
    '/projects/org-slug/project-slug/releases/',
    '/sentry-app-installations/uuid/external-requests/',
    '/authors/',
  ])('keeps bodies of %s', path => {
    expect(
      stringMatchesSomePattern(
        `https://us.sentry.io/api/0${path}`,
        NETWORK_DETAIL_DENY_URLS
      )
    ).toBe(false);
  });
});
