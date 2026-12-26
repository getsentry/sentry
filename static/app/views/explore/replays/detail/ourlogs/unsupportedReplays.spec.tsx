import {isLogsUnsupportedBySDK} from './unsupportedReplays';

describe('isLogsUnsupportedBySDK', () => {
  it('supports SDKs without a replay-logs restriction', () => {
    expect(isLogsUnsupportedBySDK('sentry.javascript.browser', '8.0.0')).toBe(false);
  });

  it('treats a missing SDK name as unsupported', () => {
    expect(isLogsUnsupportedBySDK(null, '9.24.0')).toBe(true);
    expect(isLogsUnsupportedBySDK(undefined)).toBe(true);
  });

  it('supports Cocoa SDKs that attach replay IDs to logs', () => {
    expect(isLogsUnsupportedBySDK('sentry.cocoa', '9.0.0')).toBe(false);
    expect(isLogsUnsupportedBySDK('sentry.cocoa', '9.24.0')).toBe(false);
    expect(isLogsUnsupportedBySDK('sentry.cocoa', '10.1.2')).toBe(false);
  });

  it('does not support older Cocoa SDKs', () => {
    expect(isLogsUnsupportedBySDK('sentry.cocoa', '8.55.0')).toBe(true);
    expect(isLogsUnsupportedBySDK('sentry.cocoa', '8.99.99')).toBe(true);
  });

  it('does not support Cocoa replays with an unknown version', () => {
    expect(isLogsUnsupportedBySDK('sentry.cocoa', null)).toBe(true);
    expect(isLogsUnsupportedBySDK('sentry.cocoa', undefined)).toBe(true);
    expect(isLogsUnsupportedBySDK('sentry.cocoa', 'not-a-version')).toBe(true);
  });
});
