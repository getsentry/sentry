import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {
  getSsoUrl,
  OrganizationPicker,
} from 'sentry/components/tokenOrganizations/organizationPicker';
import {
  useOrganizationSelection,
  type OrganizationSelection,
} from 'sentry/components/tokenOrganizations/useOrganizationSelection';
import {useTokenOrganizationOptions} from 'sentry/components/tokenOrganizations/useTokenOrganizationOptions';
import {t} from 'sentry/locale';

import {OrganizationConsentCard} from './organizationConsentCard';
import type {
  AuthorizationConsent,
  ChosenOrganizations,
  DeviceConsent,
  OAuthApplication,
  OAuthOrganization,
} from './types';
import {useOAuthOrganization} from './useOAuthOrganization';

interface UseConsentOrganizationsOptions {
  application: OAuthApplication | undefined;
  consent: AuthorizationConsent | DeviceConsent | undefined;
  /** Changes when the user has to select an application's only organization again. */
  consentKey: string | undefined;
  sessionKey: string;
  storageKey: string;
  userId: string | undefined;
}

/** Tracks the organizations that the user gives an application. */
export function useConsentOrganizations({
  application,
  consent,
  consentKey,
  sessionKey,
  storageKey,
  userId,
}: UseConsentOrganizationsOptions) {
  const chosenBefore = consent?.tokenOrganizations;
  const {options, isPending, isError, refetch} = useTokenOrganizationOptions({
    isEnabled: !!chosenBefore,
    sessionKey,
  });
  const loading = {isPending, isError, onRetry: refetch};
  const isReady = !chosenBefore || !!options;
  const selection = useOrganizationSelection({
    options: options ?? [],
    savedIds: chosenBefore?.selectedIds ?? null,
    storageKey,
    userId,
  });
  const {organization, onChange} = useOAuthOrganization(
    consent?.organizationOptions ?? [],
    consentKey,
    selection.wantedIds?.[0]
  );

  if (application?.requiresOrgLevelAccess) {
    const ssoRequired = options?.find(
      option => option.id === organization?.id
    )?.ssoRequired;
    const saveDraft = () => organization && selection.saveDraft([organization.id]);
    return {
      loading,
      single: organization && {
        organization,
        organizations: consent?.organizationOptions ?? [],
        onChange,
        saveDraft,
        ssoRequired,
      },
      canApprove: isReady && !!organization && !ssoRequired,
      chosen: {selectedOrganizationId: organization?.id} as ChosenOrganizations,
      saveDraft,
    };
  }

  return {
    loading,
    selection: chosenBefore ? selection : undefined,
    canApprove: isReady,
    chosen: (chosenBefore
      ? {organizationIds: selection.selectedIds}
      : {}) as ChosenOrganizations,
    saveDraft: () => selection.saveDraft(),
  };
}

interface ConsentOrganizationsProps {
  disabled: boolean;
  /** Loads the organizations to choose from, and the SSO that they need. */
  loading: {isError: boolean; isPending: boolean; onRetry: () => void};
  returnTo: string;
  selection?: OrganizationSelection;
  /** The organization of an application that only gets one. */
  single?: {
    onChange: (organizationId: string) => void;
    organization: OAuthOrganization;
    organizations: OAuthOrganization[];
    saveDraft: () => void;
    ssoRequired?: boolean;
  };
}

export function ConsentOrganizations({
  disabled,
  loading,
  returnTo,
  selection,
  single,
}: ConsentOrganizationsProps) {
  if (loading.isError) {
    return <LoadingError onRetry={loading.onRetry} />;
  }
  if (loading.isPending) {
    return <LoadingIndicator />;
  }

  if (single) {
    return (
      <Stack gap="sm">
        <Text as="p" size="sm" variant="muted" align="left">
          {t('With access to…')}
        </Text>
        <OrganizationConsentCard
          organization={single.organization}
          organizations={single.organizations}
          disabled={disabled}
          onChange={single.onChange}
        />
        {single.ssoRequired && (
          <Flex align="center" justify="between" gap="lg" padding="0 lg">
            <Text size="sm">{t('This organization requires SSO.')}</Text>
            <LinkButton
              size="xs"
              variant="primary"
              disabled={disabled}
              href={getSsoUrl(single.organization.slug, returnTo)}
              onClick={single.saveDraft}
            >
              {t('Continue with SSO')}
            </LinkButton>
          </Flex>
        )}
      </Stack>
    );
  }

  if (!selection || selection.options.length === 0) {
    return null;
  }

  return (
    <Stack gap="sm">
      <Text as="p" size="sm" variant="muted" align="left">
        {t('With access to…')}
      </Text>
      <OrganizationPicker selection={selection} returnTo={returnTo} disabled={disabled} />
    </Stack>
  );
}
