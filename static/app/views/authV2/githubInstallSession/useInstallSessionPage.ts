import {useEffect} from 'react';
import {useMutation, useQuery} from '@tanstack/react-query';

import {logout} from 'sentry/actionCreators/account';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useApi} from 'sentry/utils/useApi';
import {canRetryOAuthRequest} from 'sentry/views/authV2/oauth/errors';

import type {InstallSessionPage} from './types';

const POLL_INTERVAL = 3000;

export function useInstallSessionPage(sessionId: string) {
  const api = useApi({persistInFlight: true});
  const query = useQuery({
    ...apiOptions.as<InstallSessionPage>()('/github-install-sessions/$sessionId/', {
      path: {sessionId},
      staleTime: 0,
      allowAuthError: true,
    }),
    gcTime: 0,
    retry: false,
    // The request can move on in another tab, or in the background.
    refetchOnWindowFocus: true,
    refetchInterval: ({state}) => {
      const stage = state.data?.json.stage;
      const isInProgress = stage === 'github' || stage === 'linking';
      return isInProgress && (!state.error || canRetryOAuthRequest(state.error))
        ? POLL_INTERVAL
        : false;
    },
  });

  // The server decides where to go to sign in, or to pass an organization's SSO or 2FA.
  const redirectUrl =
    query.data?.stage === 'redirect' ? query.data.redirectUrl : undefined;
  useEffect(() => {
    if (redirectUrl) {
      testableWindowLocation.replace(redirectUrl);
    }
  }, [redirectUrl]);

  const switchAccount = useMutation({
    // Stays here unless single logout has to happen at the SSO provider. The page then
    // asks for a sign-in that leads back to it.
    mutationFn: () => logout(api, {redirect: false}),
    onSuccess: async didRedirect => {
      if (!didRedirect) {
        await query.refetch({throwOnError: true});
      }
    },
  });

  return {
    page: query.data && query.data.stage !== 'redirect' ? query.data : undefined,
    error: query.error,
    isLoading: query.isPending || redirectUrl !== undefined,
    retry: () => void query.refetch(),
    switchAccount,
  };
}
