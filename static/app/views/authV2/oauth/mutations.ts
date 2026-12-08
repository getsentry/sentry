import {mutationOptions} from '@tanstack/react-query';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {
  ConsentDecision,
  DeviceCompletion,
  OAuthRedirect,
  OAuthServiceAccount,
} from './types';

export function authorizationDecisionMutationOptions() {
  return mutationOptions({
    gcTime: 0,
    retry: false,
    mutationFn: (decision: ConsentDecision & {transactionId: string}) =>
      fetchMutation<OAuthRedirect>({
        url: getApiUrl('/auth/oauth/authorize/'),
        method: 'POST',
        data: {...decision},
      }),
  });
}

export function deviceDecisionMutationOptions() {
  return mutationOptions({
    gcTime: 0,
    retry: false,
    mutationFn: (decision: ConsentDecision & {userCode: string}) =>
      fetchMutation<DeviceCompletion>({
        url: getApiUrl('/auth/oauth/device/'),
        method: 'POST',
        data: {...decision},
      }),
  });
}

/** Create a service account that holds exactly the scopes the application requests. */
export function createServiceAccountMutationOptions(organizationSlug: string) {
  return mutationOptions({
    retry: false,
    mutationFn: (data: {name: string; scopes: string[]}) =>
      fetchMutation<OAuthServiceAccount>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/service-accounts/', {
          path: {organizationIdOrSlug: organizationSlug},
        }),
        method: 'POST',
        data: {...data, allProjects: true},
      }),
  });
}
