import * as Sentry from '@sentry/react';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {replayIntegration} from 'getsentry/utils/replayIntegration';
import {replayMaskFn, useReplayInit, useReplayReady} from 'getsentry/utils/useReplayInit';

jest.mock('getsentry/utils/replayIntegration', () => ({
  replayIntegration: jest.fn(() => ({name: 'Replay'})),
}));

describe('useReplayReady', () => {
  it('returns false before the replay integration is registered', () => {
    // Regression: `let replayRef: ... | null;` without an initializer left
    // the singleton as `undefined`, so `useState(() => replayRef !== null)`
    // started `ready` as `true` before init ran.
    const {result} = renderHookWithProviders(() => useReplayReady());

    expect(result.current).toBe(false);
  });
});

describe('useReplayInit', () => {
  const nodeEnv = process.env.NODE_ENV;

  afterEach(() => {
    process.env.NODE_ENV = nodeEnv;
  });

  it('loads the replay SDK on the first interaction, not on mount', async () => {
    process.env.NODE_ENV = 'production';
    const client = {
      addIntegration: jest.fn(),
      getOptions: () => ({}),
      on: jest.fn(() => () => {}),
    };
    jest
      .mocked(Sentry.getClient)
      .mockReturnValue(client as unknown as ReturnType<typeof Sentry.getClient>);

    const {result} = renderHookWithProviders(() => useReplayInit());

    // Let an import that was wrongly started on mount settle
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(replayIntegration).not.toHaveBeenCalled();
    expect(client.on).toHaveBeenCalledWith('beforeSendEvent', expect.any(Function));

    window.dispatchEvent(new Event('pointerdown'));

    await waitFor(() => expect(result.current).toBe(true));
    expect(client.addIntegration).toHaveBeenCalledWith({name: 'Replay'});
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
