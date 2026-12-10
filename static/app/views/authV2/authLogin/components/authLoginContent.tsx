import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import {AnimatePresence, motion} from 'framer-motion';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {AuthConfig} from 'sentry/types/auth';
import {AuthCritter} from 'sentry/views/authV2/authCritter';
import type {AuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';
import type {AuthenticatedResult, MfaMethod} from 'sentry/views/authV2/authLogin/types';

import {AccountAuthentication} from './accountAuthentication';
import {OrganizationSwitcher} from './organizationSwitcher';
import {RequiredOrganizationSso} from './requiredOrganizationSso';

export type AuthLoginState =
  | 'auth_config_error'
  | 'login'
  | 'mfa'
  | 'organization_error'
  | 'organization_sso';

export function AuthLoginContent({
  accountAuthConfig,
  authOrganization,
  canRegister,
  hasAuthOrganizationError,
  hasInitialAuthConfigError,
  isAuthConfigFetching,
  isAuthOrganizationFetching,
  isOrganizationSlugInputVisible,
  loginConfig,
  mainState,
  onAuthenticated,
  onCancelMfa,
  onCancelPendingMfa,
  onClearOrganization,
  onClearOrganizationSso,
  onCloseOrganizationSlugInput,
  onMfaRequired,
  onOpenOrganizationSlugInput,
  onRetryAuthConfig,
  onRetryAuthOrganization,
  onSelectOrganization,
  organizationSlug,
  organizationSsoOnly,
  pendingMfaMethods,
  showEmailAuth,
}: {
  accountAuthConfig: AuthConfig | undefined;
  authOrganization: AuthOrganization | undefined;
  canRegister: boolean;
  hasAuthOrganizationError: boolean;
  hasInitialAuthConfigError: boolean;
  isAuthConfigFetching: boolean;
  isAuthOrganizationFetching: boolean;
  isOrganizationSlugInputVisible: boolean;
  loginConfig: AuthConfig | undefined;
  mainState: AuthLoginState;
  onAuthenticated: (result: AuthenticatedResult) => void;
  onCancelMfa: () => void;
  onCancelPendingMfa: () => void;
  onClearOrganization: (() => void) | undefined;
  onClearOrganizationSso: (() => void) | undefined;
  onCloseOrganizationSlugInput: () => void;
  onMfaRequired: (methods: MfaMethod[]) => void;
  onOpenOrganizationSlugInput: () => void;
  onRetryAuthConfig: () => void;
  onRetryAuthOrganization: () => void;
  onSelectOrganization: (organizationSlug: string) => void;
  organizationSlug: string | undefined;
  organizationSsoOnly: AuthOrganization | null;
  pendingMfaMethods: MfaMethod[] | undefined;
  showEmailAuth: boolean;
}) {
  const theme = useTheme();

  return (
    <Stack position="relative" width="100%" maxWidth="360px" gap="2xl">
      <Heading as="h1" size="3xl" align="center">
        {t('Sign in to Sentry')}
      </Heading>

      <AnimatePresence initial={false} mode="wait">
        <MotionStack
          key={mainState}
          width="100%"
          gap="lg"
          initial={{opacity: 0, y: -10}}
          animate={{opacity: 1, y: 0}}
          exit={{opacity: 0, y: 10}}
          transition={theme.motion.framer.smooth.moderate}
        >
          {hasInitialAuthConfigError ? (
            <Stack gap="md">
              <Alert variant="danger">
                {t('Unable to load the login page. Try again.')}
              </Alert>
              <Button
                analyticsEventKey="auth.login.retry_clicked"
                analyticsEventName="Auth: Login Retry Clicked"
                analyticsParams={{stage: 'auth_config'}}
                busy={isAuthConfigFetching}
                onClick={onRetryAuthConfig}
              >
                {t('Retry')}
              </Button>
            </Stack>
          ) : hasAuthOrganizationError ? (
            <Stack gap="md">
              <Alert variant="danger">
                {t('Unable to load organization authentication. Please try again.')}
              </Alert>
              <Button
                analyticsEventKey="auth.login.retry_clicked"
                analyticsEventName="Auth: Login Retry Clicked"
                analyticsParams={{stage: 'organization_config'}}
                busy={isAuthOrganizationFetching}
                onClick={onRetryAuthOrganization}
              >
                {t('Retry')}
              </Button>
            </Stack>
          ) : pendingMfaMethods ? (
            <AccountAuthentication
              authConfig={loginConfig}
              mfaMethods={pendingMfaMethods}
              onCancelMfa={onCancelPendingMfa}
              onAuthenticated={onAuthenticated}
              onMfaRequired={onMfaRequired}
            />
          ) : organizationSsoOnly ? (
            <RequiredOrganizationSso
              authOrganization={organizationSsoOnly}
              onClear={onClearOrganizationSso}
            />
          ) : (
            <Fragment>
              <AccountAuthentication
                authConfig={accountAuthConfig}
                organizationSlug={organizationSlug}
                showEmailAuth={showEmailAuth}
                onAuthenticated={onAuthenticated}
                onCancelMfa={onCancelMfa}
                onMfaRequired={onMfaRequired}
              >
                <AccountAuthentication.Context>
                  <OrganizationSwitcher
                    authOrganization={authOrganization}
                    isInputVisible={isOrganizationSlugInputVisible}
                    onCancel={onCloseOrganizationSlugInput}
                    onClear={onClearOrganization}
                    onOpen={onOpenOrganizationSlugInput}
                    onSelect={onSelectOrganization}
                  />
                </AccountAuthentication.Context>
              </AccountAuthentication>
              {canRegister && (
                <Text as="div" align="center" size="sm">
                  {tct('New to Sentry? [register:Create an account]', {
                    register: <Link to="/auth/register/" />,
                  })}
                </Text>
              )}
            </Fragment>
          )}
        </MotionStack>
      </AnimatePresence>
      <AuthCritter />
    </Stack>
  );
}

const MotionStack = motion.create(Stack);
