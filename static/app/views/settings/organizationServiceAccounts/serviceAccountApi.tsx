import {useMutation, useQueryClient} from '@tanstack/react-query';

import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {
  NewServiceAccountToken,
  ServiceAccount,
  ServiceAccountInput,
  ServiceAccountOAuthApplication,
  ServiceAccountToken,
  ServiceAccountTokenInput,
} from './types';

export function serviceAccountsApiOptions(
  organization: Organization,
  {cursor}: {cursor?: string} = {}
) {
  return apiOptions.as<ServiceAccount[]>()(
    '/organizations/$organizationIdOrSlug/service-accounts/',
    {path: {organizationIdOrSlug: organization.slug}, query: {cursor}, staleTime: 0}
  );
}

export function serviceAccountApiOptions(
  organization: Organization,
  serviceAccountId: string
) {
  return apiOptions.as<ServiceAccount>()(
    '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/',
    {path: {organizationIdOrSlug: organization.slug, serviceAccountId}, staleTime: 0}
  );
}

export function useCreateServiceAccount(organization: Organization) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: ServiceAccountInput) =>
      fetchMutation<ServiceAccount>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/service-accounts/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data: {...data},
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: serviceAccountsApiOptions(organization).queryKey,
      }),
  });
}

export function useUpdateServiceAccount(
  organization: Organization,
  serviceAccountId: string
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: ServiceAccountInput) =>
      fetchMutation<ServiceAccount>({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        ),
        method: 'PUT',
        data: {...data},
      }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({
          queryKey: serviceAccountApiOptions(organization, serviceAccountId).queryKey,
        }),
        queryClient.invalidateQueries({
          queryKey: serviceAccountsApiOptions(organization).queryKey,
        }),
      ]),
  });
}

export function useDeleteServiceAccount(
  organization: Organization,
  serviceAccountId: string
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        ),
        method: 'DELETE',
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: serviceAccountsApiOptions(organization).queryKey,
      }),
  });
}

export function serviceAccountTokensApiOptions(
  organization: Organization,
  serviceAccountId: string,
  {cursor}: {cursor?: string} = {}
) {
  return apiOptions.as<ServiceAccountToken[]>()(
    '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/tokens/',
    {
      path: {organizationIdOrSlug: organization.slug, serviceAccountId},
      query: {cursor},
      staleTime: 0,
    }
  );
}

export function useCreateServiceAccountToken(
  organization: Organization,
  serviceAccountId: string,
  onCreated: (token: NewServiceAccountToken) => void
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (data: ServiceAccountTokenInput) => {
      const token = await fetchMutation<NewServiceAccountToken>({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/tokens/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        ),
        method: 'POST',
        data: {...data},
      });
      // Hand the secret to the reveal flow without retaining it as mutation data.
      onCreated(token);
    },
    onSuccess: () =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/tokens/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        )
      ),
  });
}

export function useRevokeServiceAccountToken(
  organization: Organization,
  serviceAccountId: string
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (tokenId: string) =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/tokens/$tokenId/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId, tokenId}}
        ),
        method: 'DELETE',
      }),
    onSuccess: () =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/tokens/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        )
      ),
  });
}

export function serviceAccountOAuthApplicationsApiOptions(
  organization: Organization,
  serviceAccountId: string,
  {cursor}: {cursor?: string} = {}
) {
  return apiOptions.as<ServiceAccountOAuthApplication[]>()(
    '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/oauth-apps/',
    {
      path: {organizationIdOrSlug: organization.slug, serviceAccountId},
      query: {cursor},
      staleTime: 0,
    }
  );
}

export function useRevokeServiceAccountOAuthApplication(
  organization: Organization,
  serviceAccountId: string
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (applicationId: string) =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/oauth-apps/$applicationId/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              serviceAccountId,
              applicationId,
            },
          }
        ),
        method: 'DELETE',
      }),
    onSuccess: () =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/service-accounts/$serviceAccountId/oauth-apps/',
          {path: {organizationIdOrSlug: organization.slug, serviceAccountId}}
        )
      ),
  });
}
