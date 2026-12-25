import {useIsMutating, useMutation, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';

import type {Policy, Subscription} from 'getsentry/types';

export function policiesOptions(subscription: Subscription) {
  return apiOptions.as<Record<string, Policy>>()(
    '/customers/$organizationIdOrSlug/policies/',
    {path: {organizationIdOrSlug: subscription.slug}, staleTime: 0}
  );
}

export function useAcceptPolicy(subscription: Subscription, policy: Policy) {
  const queryClient = useQueryClient();
  const {queryKey} = policiesOptions(subscription);
  // Rows that share a parent policy also share its pending state
  const mutationKey = ['accept-policy', subscription.slug, policy.slug];
  const isAccepting = useIsMutating({mutationKey}) > 0;

  const {mutate} = useMutation({
    mutationKey,
    mutationFn: ({slug, version}: Policy) =>
      fetchMutation<Policy>({
        url: getApiUrl('/customers/$organizationIdOrSlug/policies/', {
          path: {organizationIdOrSlug: subscription.slug},
        }),
        method: 'POST',
        data: {policy: slug, version},
      }),
    onSuccess: data => {
      queryClient.setQueryData(
        queryKey,
        previous => previous && {...previous, json: {...previous.json, [data.slug]: data}}
      );
    },
    onError: async error => {
      // The policy was already accepted, for example in another tab. Awaiting
      // the refresh keeps the policy pending until its consent is up to date.
      if (error instanceof RequestError && error.status === 409) {
        await queryClient.invalidateQueries({queryKey});
        return;
      }
      toast.error(t('Unable to accept policy. Please try again.'));
    },
  });

  const acceptPolicy = () => {
    // The modal stays clickable while it animates out, so check the cache
    // instead of the rendered isAccepting
    if (queryClient.isMutating({mutationKey}) === 0) {
      mutate(policy);
    }
  };

  return {acceptPolicy, isAccepting};
}
