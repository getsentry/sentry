import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {authorizableServiceAccountsQueryOptions} from './queries';
import type {OAuthOrganization} from './types';
import {useOAuthOrganization} from './useOAuthOrganization';

interface UseOAuthServiceAccountOptions {
  /** Identifies the prepared consent, so a selection never outlives it. */
  consentKey: string | undefined;
  /**
   * Organizations with a service account the approver may authorize. A service account
   * belongs to one organization, so this applies to any application, org-scoped or not.
   */
  organizations: OAuthOrganization[];
  scopes: string[];
}

/**
 * Lets the approver authorize a service account instead of themselves. Choosing the
 * option asks for the account's organization, then the account. Selections reset when
 * the consent changes.
 */
export function useOAuthServiceAccount({
  consentKey,
  organizations,
  scopes,
}: UseOAuthServiceAccountOptions) {
  const [activeKey, setActiveKey] = useState<string>();
  const active = consentKey !== undefined && activeKey === consentKey;
  const {organization, onChange: selectOrganization} = useOAuthOrganization(
    organizations,
    consentKey
  );

  const selectionKey = `${consentKey}:${organization?.id}`;
  const [selection, setSelection] = useState<{
    selectionKey: string;
    serviceAccountId: string;
  }>();

  const query = useQuery({
    ...authorizableServiceAccountsQueryOptions(organization?.slug ?? ''),
    enabled: active && !!organization,
  });

  const options = (query.data ?? []).map(serviceAccount => ({
    ...serviceAccount,
    /** Requested scopes the account lacks. It can't be authorized while any are missing. */
    missingScopes: scopes.filter(scope => !serviceAccount.scopes.includes(scope)),
  }));
  const selected =
    active && selection?.selectionKey === selectionKey
      ? options.find(
          option =>
            option.id === selection.serviceAccountId && option.missingScopes.length === 0
        )
      : undefined;

  return {
    available: organizations.length > 0,
    active,
    organization: active ? organization : undefined,
    organizations,
    options,
    isPending: query.isPending,
    isError: query.isError,
    selected,
    setActive: (value: boolean) => setActiveKey(value ? consentKey : undefined),
    selectOrganization,
    select: (serviceAccountId: string) => setSelection({selectionKey, serviceAccountId}),
  };
}
