import {useInfiniteQuery} from '@tanstack/react-query';
import sortBy from 'lodash/sortBy';
import {useStore} from 'zustand';

import {ConfigStore} from 'sentry/stores/configStore';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {InfiniteApiQueryKey} from 'sentry/utils/api/apiQueryKey';

import type {TokenOrganizationOption} from './types';

interface TokenOrganizationOptionsParams {
  isEnabled: boolean;
  /** Keeps the organizations of accounts apart on a page where the user can switch accounts. */
  sessionKey?: string;
}

/** Whether people can choose the organizations of tokens and applications. */
export function useHasTokenOrganizations() {
  return useStore(ConfigStore, state => state.features.has('api:token-organizations'));
}

/** The organizations the user can choose from. Undefined until all of them are loaded. */
export function useTokenOrganizationOptions({
  isEnabled,
  sessionKey,
}: TokenOrganizationOptionsParams) {
  const sentryUrl = useStore(ConfigStore, state => state.links.sentryUrl);
  const queryOptions = apiOptions.asInfinite<TokenOrganizationOption[]>()(
    '/organizations/',
    {
      host: sentryUrl, // The control silo has the organizations of every region.
      query: {expand: 'ssoRequired', query: 'status:active', per_page: 100},
      staleTime: 0,
    }
  );
  const queryKey: InfiniteApiQueryKey = queryOptions.queryKey;
  const result = useInfiniteQuery({
    ...queryOptions,
    queryKey: [...queryKey, {sessionKey}] as const,
    enabled: isEnabled,
    retry: false,
  });
  useFetchAllPages({result, enabled: isEnabled});

  // A partial list would leave out organizations that start selected.
  const isComplete = isEnabled && !!result.data && !result.hasNextPage;
  // A failed reload keeps the list that is already there.
  const isError = result.isError && !isComplete;
  return {
    options: isComplete
      ? sortBy(
          result.data.pages.flatMap(page => page.json),
          option => option.name.toLowerCase()
        )
      : undefined,
    isPending: isEnabled && !isComplete && !isError,
    isError,
    refetch: result.refetch,
  };
}
