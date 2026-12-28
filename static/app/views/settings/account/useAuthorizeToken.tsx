import {useEffect} from 'react';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {TokenSsoOrganization} from 'sentry/types/user';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useApi} from 'sentry/utils/useApi';
import {
  readStorageValue,
  removeStorageValue,
  writeStorageValue,
} from 'sentry/utils/useSessionStorage';

import {apiTokensOptions} from './apiTokensOptions';

// Kept in session storage instead of the URL, so that a link can't authorize a token.
export const PENDING_AUTHORIZATION_KEY = 'pending-token-sso-authorization';

interface TokenAuthorization {
  organization: Pick<TokenSsoOrganization, 'id' | 'name'>;
  tokenId: string;
}

/**
 * Authorizes a personal token for an organization that requires SSO. If the user hasn't
 * completed SSO there, sends them to do it and authorizes the token when they come back.
 */
export function useAuthorizeToken() {
  const api = useApi();
  const queryClient = useQueryClient();

  const {mutate, isPending} = useMutation({
    mutationFn: ({
      tokenId,
      organization,
      isReturning,
    }: TokenAuthorization & {isReturning: boolean}) =>
      api.requestPromise(
        getApiUrl('/api-tokens/$tokenId/sso-authorizations/', {path: {tokenId}}),
        {
          method: 'POST',
          data: {organizationId: organization.id},
          // The API client sends the user to SSO when it's required, but only once.
          allowAuthError: isReturning,
        }
      ),
    onMutate: ({tokenId, organization, isReturning}) => {
      if (!isReturning) {
        writeStorageValue(PENDING_AUTHORIZATION_KEY, {tokenId, organization});
      }
    },
    onSuccess: (_data, {organization}) => {
      toast.success(t('Authorized the token for %s', organization.name));
      return queryClient.invalidateQueries({queryKey: apiTokensOptions.queryKey});
    },
    onError: (_error, {organization, isReturning}) => {
      toast.error(
        isReturning
          ? t(
              "Unable to authorize the token for %s. Make sure you've completed SSO and try again.",
              organization.name
            )
          : t(
              'Unable to authorize the token for %s. Please try again.',
              organization.name
            )
      );
    },
    onSettled: () => removeStorageValue(PENDING_AUTHORIZATION_KEY),
  });

  useEffect(() => {
    const pending = readStorageValue<TokenAuthorization | null>(
      PENDING_AUTHORIZATION_KEY,
      null
    );
    if (pending) {
      removeStorageValue(PENDING_AUTHORIZATION_KEY);
      mutate({...pending, isReturning: true});
    }
  }, [mutate]);

  return {
    authorizeToken: (authorization: TokenAuthorization) =>
      mutate({...authorization, isReturning: false}),
    isPending,
  };
}
