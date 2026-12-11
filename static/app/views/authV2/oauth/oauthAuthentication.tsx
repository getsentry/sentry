import {useCallback, useState, type ReactNode} from 'react';
import {css} from '@emotion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {AuthConfig} from 'sentry/types/auth';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {AccountAuthentication} from 'sentry/views/authV2/authLogin/components/accountAuthentication';
import {OrganizationCard} from 'sentry/views/authV2/authLogin/components/organizationCard';
import {OrganizationSlugInput} from 'sentry/views/authV2/authLogin/components/organizationSlugInput';
import {OrganizationSsoButton} from 'sentry/views/authV2/authLogin/components/organizationSsoButton';
import {useAuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';
import type {AuthenticatedResult, MfaMethod} from 'sentry/views/authV2/authLogin/types';

export function getSignupHref(
  authConfig: AuthConfig,
  returnTo: string
): string | undefined {
  if (authConfig.canRegister) {
    // Registration reads the post-login destination from the session that this
    // flow's auth config request set, so it needs no `next` param.
    return '/auth/register/';
  }
  if (!authConfig.signupUrl) {
    return undefined;
  }
  // The external signup is a separate request, so it needs the destination explicitly.
  const url = new URL(authConfig.signupUrl, window.location.origin);
  url.searchParams.set('next', new URL(returnTo, window.location.origin).toString());
  return url.toString();
}

interface OAuthAuthenticationProps {
  authConfig: AuthConfig;
  onAuthenticated: (result: AuthenticatedResult, config: AuthConfig) => void;
  returnTo: string;
  footer?: ReactNode;
  isPreparingConsent?: boolean;
}

export function OAuthAuthentication({
  authConfig,
  footer,
  isPreparingConsent = false,
  onAuthenticated,
  returnTo,
}: OAuthAuthenticationProps) {
  const handleAuthenticated = useCallback(
    (result: AuthenticatedResult) => onAuthenticated(result, authConfig),
    [authConfig, onAuthenticated]
  );
  const [mfaMethods, setMfaMethods] = useState<MfaMethod[] | null>();
  const [organizationSlug, setOrganizationSlug] = useState(
    authConfig.singleOrganizationSlug
  );
  const [showOrganizationInput, setShowOrganizationInput] = useState(false);
  const organizationQuery = useAuthOrganization(organizationSlug);
  const organization = organizationQuery.data;
  const requiresSso = organization?.ssoRequired && !organization.authenticated;
  const signupHref = getSignupHref(authConfig, returnTo);
  const pendingMfa =
    mfaMethods === undefined
      ? authConfig.pendingMfa?.mfaMethods
      : (mfaMethods ?? undefined);

  if (!pendingMfa && organizationSlug && organizationQuery.isPending) {
    return null;
  }

  if (!pendingMfa && organizationSlug && organizationQuery.isError) {
    return (
      <Stack gap="md">
        <Alert variant="danger">
          {getRequestErrorUserMessage(organizationQuery.error)}
        </Alert>
        <Button onClick={() => void organizationQuery.refetch()}>{t('Try again')}</Button>
      </Stack>
    );
  }

  return (
    <fieldset
      disabled={isPreparingConsent}
      aria-busy={isPreparingConsent}
      css={css`
        border: 0;
        margin: 0;
        padding: 0;
        min-width: 0;
      `}
    >
      <AccountAuthentication
        authConfig={requiresSso ? undefined : authConfig}
        mfaMethods={pendingMfa}
        onMfaRequired={setMfaMethods}
        onCancelMfa={() => setMfaMethods(null)}
        onAuthenticated={handleAuthenticated}
        organizationSlug={organizationSlug}
        showEmailAuth={!requiresSso}
      >
        <AccountAuthentication.Context>
          {organization ? (
            <OrganizationCard
              authOrganization={organization}
              onClear={() => {
                setOrganizationSlug(undefined);
                setShowOrganizationInput(false);
              }}
              action={
                <OrganizationSsoButton
                  authOrganization={organization}
                  ssoFormAction={`/auth/login/${encodeURIComponent(organization.organization.slug)}/?next=${encodeURIComponent(returnTo)}`}
                />
              }
            />
          ) : showOrganizationInput ? (
            <OrganizationSlugInput
              onCancel={() => setShowOrganizationInput(false)}
              onSelect={setOrganizationSlug}
            />
          ) : (
            <Button onClick={() => setShowOrganizationInput(true)}>
              {t('Sign in with SSO')}
            </Button>
          )}
        </AccountAuthentication.Context>
      </AccountAuthentication>
      {pendingMfa || isPreparingConsent ? null : (
        <Container paddingTop="lg">
          {requiresSso ? (
            <Text as="p" align="center" size="sm" variant="muted">
              {tct(
                'New to Sentry? Sign in with [provider] to create your account. If you can’t, ask an admin of [organization] for access.',
                {
                  provider: organization.provider?.name ?? t('SSO'),
                  organization: organization.organization.name,
                }
              )}
            </Text>
          ) : footer ? (
            footer
          ) : signupHref ? (
            <Text as="p" align="center" size="sm">
              {tct('New to Sentry? [register:Create an account]', {
                // ExternalLink covers both targets: the SaaS signup is on another
                // site, and a full page load into /auth/register/ works too.
                register: <ExternalLink href={signupHref} openInNewTab={false} />,
              })}
            </Text>
          ) : (
            <Text as="p" align="center" size="sm" variant="muted">
              {t('New to Sentry? Ask a Sentry admin to invite you.')}
            </Text>
          )}
        </Container>
      )}
    </fieldset>
  );
}
