import {useQueries} from '@tanstack/react-query';

import type {ExplorerAutofixState} from 'sentry/components/events/autofix/useExplorerAutofix';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {pullRequestFilesApiOptions} from 'sentry/views/seer/utils/pullRequestFiles';
import type {RepositoryPullRequestFilesResponse} from 'sentry/views/seerWorkflows/overview/types';

const PUSH_RECHECK_INTERVAL_MS = 5_000;
const PUSH_RECHECK_WINDOW_MS = 2 * 60_000;

export function usePullRequestDiffs(
  runState: ExplorerAutofixState | null,
  enabled: boolean
) {
  const {slug} = useOrganization();
  const pullRequests = Object.values(runState?.repo_pr_states ?? {}).filter(
    pullRequest => enabled && pullRequest.pr_number
  );

  return useQueries({
    queries: pullRequests.map(
      ({repo_name, pr_number, pr_url, commit_sha, pr_creation_status}) => ({
        ...pullRequestFilesApiOptions(slug, repo_name, pr_number, pr_url),
        refetchInterval: (query: {
          state: {
            dataUpdatedAt: number;
            errorUpdatedAt: number;
            data?: {json: RepositoryPullRequestFilesResponse};
          };
        }) =>
          pr_creation_status === 'completed' &&
          query.state.data &&
          query.state.data.json.headSha !== commit_sha &&
          Math.max(query.state.dataUpdatedAt, query.state.errorUpdatedAt) -
            Date.parse(runState?.updated_at ?? '') <
            PUSH_RECHECK_WINDOW_MS
            ? PUSH_RECHECK_INTERVAL_MS
            : false,
      })
    ),
    combine: results =>
      Object.fromEntries(
        results.map(({data, error, isPending}, index) => {
          const pullRequest = pullRequests[index]!;
          return [
            pullRequest.repo_name,
            {
              files: data?.files ?? [],
              headSha: data?.headSha,
              isPending,
              isLoadingError: !isPending && !data,
              errorStatus: error instanceof RequestError ? error.status : undefined,
              pullRequest,
            },
          ];
        })
      ),
  });
}
