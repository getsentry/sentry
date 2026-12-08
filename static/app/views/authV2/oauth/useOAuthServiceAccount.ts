import {useState} from 'react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {createServiceAccountMutationOptions} from './mutations';
import {authorizableServiceAccountsQueryOptions} from './queries';
import type {OAuthOrganization, OAuthServiceAccount} from './types';

// A service account has no identity to share, so it can't serve these scopes.
const IDENTITY_SCOPES = new Set(['openid', 'profile', 'email']);

export interface ServiceAccountOption extends OAuthServiceAccount {
  /** Requested scopes the account lacks. It can't be authorized while any are missing. */
  missingScopes: string[];
}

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
  const queryClient = useQueryClient();
  const organizationSlug = organization?.slug ?? '';
  const selectionKey = `${consentKey}:${organization?.id}`;
  const [selection, setSelection] = useState<{
    selectionKey: string;
    serviceAccountId: string;
  }>();

  const queryOptions = authorizableServiceAccountsQueryOptions(organizationSlug);
  const [isDrafting, setIsDrafting] = useState(false);

  const query = useQuery({
    ...queryOptions,
    enabled:
      enabled && !!organization && !scopes.some(scope => IDENTITY_SCOPES.has(scope)),
  });
  const create = useMutation({
    ...createServiceAccountMutationOptions(organizationSlug),
    onSuccess: async created => {
      await queryClient.invalidateQueries({queryKey: queryOptions.queryKey});
      setSelection({selectionKey, serviceAccountId: created.id});
    },
  });

  const options: ServiceAccountOption[] = (query.data ?? []).map(serviceAccount => ({
    ...serviceAccount,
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
    /** A new account is being named. Approval waits until that is finished or cancelled. */
    isDrafting,
    setIsDrafting,
    create: (name: string, onCreated: () => void) =>
      create.mutate({name, scopes}, {onSuccess: onCreated}),
    createError: create.error,
    isCreating: create.isPending,
    resetCreate: create.reset,
  };
}
