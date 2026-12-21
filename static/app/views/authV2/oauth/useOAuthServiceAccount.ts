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
  /**
   * The organization an org-scoped application was granted on its Organization card.
   * The service account must come from it, so there's no second organization to pick.
   */
  scopedOrganization?: OAuthOrganization;
}

/**
 * Lets the approver authorize a service account instead of themselves. Choosing the
 * option asks for the account's organization, unless the application already has one,
 * then the account. Selections reset when the consent or the organization changes.
 */
export function useOAuthServiceAccount({
  consentKey,
  organizations,
  scopes,
  scopedOrganization,
}: UseOAuthServiceAccountOptions) {
  const [activeKey, setActiveKey] = useState<string>();
  const active = consentKey !== undefined && activeKey === consentKey;
  const {organization: pickedOrganization, onChange: selectOrganization} =
    useOAuthOrganization(organizations, consentKey);
  const organization = scopedOrganization ?? pickedOrganization;
  // Consent preparation already ruled out organizations with no account to offer.
  const eligible =
    !!organization && organizations.some(option => option.id === organization.id);

  const selectionKey = `${consentKey}:${organization?.id}`;
  const [selection, setSelection] = useState<{
    selectionKey: string;
    serviceAccountId: string;
  }>();

  const query = useQuery({
    ...authorizableServiceAccountsQueryOptions(organization?.slug ?? ''),
    enabled: active && eligible,
  });

  // An account missing any requested scope can't be authorized, so it isn't offered.
  const accounts = eligible
    ? (query.data ?? []).filter(account =>
        scopes.every(scope => account.scopes.includes(scope))
      )
    : [];
  const selected =
    active && selection?.selectionKey === selectionKey
      ? accounts.find(account => account.id === selection.serviceAccountId)
      : undefined;

  return {
    available: organizations.length > 0,
    active,
    organization,
    organizations,
    accounts,
    isLoading: query.isLoading,
    error: eligible ? query.error : null,
    selected,
    setActive: (value: boolean) => setActiveKey(value ? consentKey : undefined),
    selectOrganization,
    select: (serviceAccountId: string) => setSelection({selectionKey, serviceAccountId}),
  };
}
