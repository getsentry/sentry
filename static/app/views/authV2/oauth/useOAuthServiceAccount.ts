import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {authorizableServiceAccountsQueryOptions} from './queries';
import type {OAuthOrganization} from './types';

// A service account has no identity to share, so it can't serve these scopes.
const IDENTITY_SCOPES = new Set(['openid', 'profile', 'email']);

interface UseOAuthServiceAccountOptions {
  /** Identifies the prepared consent, so a selection never outlives it. */
  consentKey: string | undefined;
  /** Whether the application is limited to one organization. */
  enabled: boolean;
  organization: OAuthOrganization | undefined;
  scopes: string[];
}

/**
 * Lets the approver authorize a service account in the selected organization instead
 * of themselves. The selection resets when the organization or the consent changes.
 */
export function useOAuthServiceAccount({
  consentKey,
  enabled,
  organization,
  scopes,
}: UseOAuthServiceAccountOptions) {
  const selectionKey = `${consentKey}:${organization?.id}`;
  const [selection, setSelection] = useState<{
    selectionKey: string;
    serviceAccountId: string;
  }>();

  const query = useQuery({
    ...authorizableServiceAccountsQueryOptions(organization?.slug ?? ''),
    enabled:
      enabled && !!organization && !scopes.some(scope => IDENTITY_SCOPES.has(scope)),
  });

  const options = (query.data ?? []).map(serviceAccount => ({
    ...serviceAccount,
    /** Requested scopes the account lacks. It can't be authorized while any are missing. */
    missingScopes: scopes.filter(scope => !serviceAccount.scopes.includes(scope)),
  }));
  const selected =
    selection?.selectionKey === selectionKey
      ? options.find(
          option =>
            option.id === selection.serviceAccountId && option.missingScopes.length === 0
        )
      : undefined;

  return {
    available: query.isSuccess,
    options,
    selected,
    select: (serviceAccountId: string | null) =>
      setSelection(serviceAccountId ? {selectionKey, serviceAccountId} : undefined),
  };
}
