import {skipToken, useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';

export type AuthOrganization = {
  authenticated: boolean;
  canRegister: boolean;
  joinRequestUrl: string | null;
  loginMethod: 'demo' | 'password' | 'sso';
  memberAuthenticated: boolean;
  organization: {avatarUrl: string | null; name: string; slug: string};
  provider: {key: string; name: string} | null;
  ssoRequired: boolean;
  warnings: string[];
  /** An owner who may continue without SSO, after they verify that it's them. */
  canSkipSso?: boolean;
};

export function authOrganizationQueryOptions(organizationSlug?: string) {
  return apiOptions.as<AuthOrganization>()(
    '/auth/organizations/$organizationIdOrSlug/config/',
    {
      path: organizationSlug ? {organizationIdOrSlug: organizationSlug} : skipToken,
      staleTime: 0,
    }
  );
}

export function useAuthOrganization(organizationSlug?: string) {
  return useQuery(authOrganizationQueryOptions(organizationSlug));
}
