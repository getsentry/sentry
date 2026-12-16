describe('manual mocks', () => {
  it.each([
    'sentry/actionCreators/modal',
    'sentry/utils/analytics',
    'sentry/utils/replays/hooks/useLoadReplayReader',
    'sentry/views/explore/hooks/useTraceItemAttributes',
  ])('exports the same names as %s when mocked', moduleName => {
    const mocked = jest.requireMock<Record<string, unknown>>(moduleName);
    const actual = jest.requireActual<Record<string, unknown>>(moduleName);

    expect(Object.keys(mocked).sort()).toEqual(Object.keys(actual).sort());
  });
});
