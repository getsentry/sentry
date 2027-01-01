import {TelemetryClassifierFixture} from 'sentry-fixture/telemetryClassifier';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useClassifierOutput} from './useClassifierOutput';

const RESULT_FIELD = 'tags[sentry.enrichment.user_frustration,number]';

describe('useClassifierOutput', () => {
  it('shows every result for non-binary classifiers', () => {
    const {result} = renderHookWithProviders(useClassifierOutput, {
      initialProps: TelemetryClassifierFixture({
        outputType: 'score',
        binaryThreshold: null,
      }),
      initialRouterConfig: {
        location: {pathname: '/classifiers/1/', query: {results: 'matches'}},
      },
    });

    expect(result.current.filter).toBe('all');
    expect(result.current.resultQuery).toBe(`has:${RESULT_FIELD}`);
  });

  it('shows binary matches by default', () => {
    const {result} = renderHookWithProviders(useClassifierOutput, {
      initialProps: TelemetryClassifierFixture(),
    });

    expect(result.current.filter).toBe('matches');
    expect(result.current.resultQuery).toBe(`${RESULT_FIELD}:>=0.8`);
  });

  it('reads the binary filter from the URL', () => {
    const {result} = renderHookWithProviders(useClassifierOutput, {
      initialProps: TelemetryClassifierFixture(),
      initialRouterConfig: {
        location: {pathname: '/classifiers/1/', query: {results: 'non-matches'}},
      },
    });

    expect(result.current.resultQuery).toBe(`${RESULT_FIELD}:<0.8`);
  });

  it('falls back to the default binary filter for unknown URL values', () => {
    const {result} = renderHookWithProviders(useClassifierOutput, {
      initialProps: TelemetryClassifierFixture(),
      initialRouterConfig: {
        location: {pathname: '/classifiers/1/', query: {results: 'unknown'}},
      },
    });

    expect(result.current.filter).toBe('matches');
  });

  it('writes the selected binary filter to the URL', async () => {
    const {result, router} = renderHookWithProviders(useClassifierOutput, {
      initialProps: TelemetryClassifierFixture(),
    });

    act(() => result.current.setFilter('all'));

    await waitFor(() => expect(router.location.query.results).toBe('all'));
    expect(result.current.resultQuery).toBe(`has:${RESULT_FIELD}`);
  });
});
