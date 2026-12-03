import {queryOptions} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {ApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import {isRetryableRequestError} from 'sentry/utils/queryClientConfig';

export interface RepoAccess {
  connectedAccounts: string[];
  status:
    | 'found'
    | 'no_scm_integration'
    | 'repo_ambiguous'
    | 'repo_not_in_sentry'
    | 'repos_syncing'
    | 'scm_account_not_connected'
    | 'unknown';
  syncFailure?: string;
}

const REPO_ACCESS_POLL_INTERVAL_MS = 5_000;

interface RepoAccessCheck {
  state: {error: unknown; data?: {json: RepoAccess}};
}

function canStillChange({state}: RepoAccessCheck) {
  const access = state.data?.json;
  if (
    access?.status === 'found' ||
    access?.status === 'repo_ambiguous' ||
    (access?.status === 'unknown' && !access.syncFailure)
  ) {
    return false;
  }
  return !state.error || isRetryableRequestError(state.error);
}

export function repoAccessQueryOptions({
  orgSlug,
  repoName,
  integrationId,
  checkId,
}: {
  orgSlug: string;
  repoName: string | null;
  checkId?: string;
  integrationId?: string;
}) {
  const options = apiOptions.as<RepoAccess>()(
    '/organizations/$organizationIdOrSlug/seer/repo-access/',
    {
      path: {organizationIdOrSlug: orgSlug},
      query: {repoName: repoName ?? undefined, integrationId},
      staleTime: 0,
    }
  );
  const baseKey = options.queryKey as ApiQueryKey;
  const queryKey: ApiQueryKey = checkId ? [...baseKey, {checkId}] : baseKey;
  return {
    ...options,
    queryKey,
    retry: false as const,
    refetchInterval: (query: RepoAccessCheck) =>
      canStillChange(query) ? REPO_ACCESS_POLL_INTERVAL_MS : false,
    refetchOnWindowFocus: canStillChange,
  };
}

export function repoAccessInstallScope(orgSlug: string, pauseId: string) {
  return queryOptions({
    queryKey: ['seer-scm-installed-integration', orgSlug, pauseId],
    queryFn: (): string | null => null,
    initialData: null,
    enabled: false,
  });
}
