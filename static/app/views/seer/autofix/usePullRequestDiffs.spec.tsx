import {
  act,
  cleanup,
  renderHookWithProviders,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import type {ExplorerAutofixState} from 'sentry/components/events/autofix/useExplorerAutofix';

import {usePullRequestDiffs} from './usePullRequestDiffs';

const LOADED_AT = Date.parse('2026-01-01T00:00:00Z');
const PUSHED_AT = LOADED_AT + 60_000;
const RETURNED_AT = LOADED_AT + 10 * 60_000;

function makeRunState(commitSha: string, updatedAt: number): ExplorerAutofixState {
  return {
    run_id: 123,
    blocks: [],
    status: 'completed',
    updated_at: new Date(updatedAt).toISOString(),
    repo_pr_states: {
      'org/repo': {
        repo_name: 'org/repo',
        pr_number: 42,
        pr_url: 'https://github.com/org/repo/pull/42',
        branch_name: 'fix/issue',
        commit_sha: commitSha,
        pr_creation_error: null,
        pr_creation_status: 'completed',
        pr_id: 1,
        title: 'Fix issue',
      },
    },
  };
}

function mockHeadSha(headSha: string) {
  return MockApiClient.addMockResponse({
    url: '/organizations/org-slug/repos/pull-request-files/',
    body: {files: [], headSha},
  });
}

describe('usePullRequestDiffs', () => {
  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(LOADED_AT);
  });

  afterEach(() => {
    try {
      cleanup();
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
    }
  });

  it("asks for each pull request's files by its URL", async () => {
    const request = mockHeadSha('head');
    renderHookWithProviders(
      (runState: ExplorerAutofixState) => usePullRequestDiffs(runState, true),
      {initialProps: makeRunState('head', LOADED_AT)}
    );

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/repos/pull-request-files/',
        expect.objectContaining({
          query: {
            repo: 'org/repo',
            number: 42,
            url: 'https://github.com/org/repo/pull/42',
          },
        })
      )
    );
  });

  it('loads the new diff when the push was seen long after it happened', async () => {
    mockHeadSha('old');
    const {result, rerender} = renderHookWithProviders(
      (runState: ExplorerAutofixState) => usePullRequestDiffs(runState, true),
      {initialProps: makeRunState('old', LOADED_AT)}
    );
    await waitFor(() => expect(result.current['org/repo']?.headSha).toBe('old'));

    mockHeadSha('new');
    jest.setSystemTime(RETURNED_AT);
    rerender(makeRunState('new', PUSHED_AT));
    await act(() => jest.advanceTimersByTimeAsync(6_000));

    expect(result.current['org/repo']?.headSha).toBe('new');
  });

  it('stops rechecking once a fetch is well past the push', async () => {
    mockHeadSha('old');
    const {result, rerender} = renderHookWithProviders(
      (runState: ExplorerAutofixState) => usePullRequestDiffs(runState, true),
      {initialProps: makeRunState('old', LOADED_AT)}
    );
    await waitFor(() => expect(result.current['org/repo']?.headSha).toBe('old'));

    const recheck = mockHeadSha('old');
    jest.setSystemTime(RETURNED_AT);
    rerender(makeRunState('new', PUSHED_AT));
    await act(() => jest.advanceTimersByTimeAsync(60_000));

    expect(recheck).toHaveBeenCalledTimes(1);
  });
});
