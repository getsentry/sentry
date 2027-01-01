import {Fragment, useCallback, useEffect, useRef, useState} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {useTheme} from '@emotion/react';
import {useQuery} from '@tanstack/react-query';
import {AnimatePresence, motion} from 'motion/react';
import {useQueryState} from 'nuqs';
import {useStore} from 'zustand';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getDjangoMessageAlertVariant} from 'sentry/utils/getDjangoMessageAlertVariant';
import {MarkedText} from 'sentry/utils/marked/markedText';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {shouldPreloadData} from 'sentry/utils/shouldPreloadData';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {parseAsSingleScalar} from 'sentry/utils/url/parseAsSingleScalar';
import {useParams} from 'sentry/utils/useParams';
import {AuthCritter} from 'sentry/views/authV2/authCritter';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {AccountAuthentication} from './components/accountAuthentication';
import {EmailVerification} from './components/emailVerification';
import {OrganizationSwitcher} from './components/organizationSwitcher';
import {RequiredOrganizationSso} from './components/requiredOrganizationSso';
import {SsoFallback} from './components/ssoFallback';
import {SwitchAccountAlert} from './components/switchAccountAlert';
import {authConfigQueryOptions} from './hooks/useAuthConfig';
import {authOrganizationQueryOptions} from './hooks/useAuthOrganization';
import {useDemoLogin} from './hooks/useDemoLogin';
import {
  type EmailAuthResult,
  type EmailCodeSent,
  submitSsoFallback,
} from './hooks/useEmailAuth';
import {useSingleOrganizationLogin} from './hooks/useSingleOrganizationLogin';
import type {AuthenticatedResult, MfaMethod} from './types';

export default function AuthLogin() {
  const theme = useTheme();
  const {orgSlug} = useParams<{orgSlug?: string}>();
  const location = useLocation();
  const [requestedNextUri] = useQueryState('next', parseAsSingleScalar);
  const hasStartedAnalyticsSession = useRef(false);
  const config = useStore(ConfigStore);
  // Django messages, such as SSO failures that redirect back here, are only shown by
  // the app's global alerts when data is preloaded, which login pages never do.
  const djangoMessages = shouldPreloadData(config) ? [] : config.messages;

  const {
    data: authConfig,
    error: authConfigError,
    isFetching: isAuthConfigFetching,
    isPending: isAuthConfigPending,
    refetch: refetchAuthConfig,
  } = useQuery({...authConfigQueryOptions, refetchOnWindowFocus: true});
  const {
    data: authOrganization,
    error: authOrganizationError,
    isFetching: isAuthOrganizationFetching,
    isPending: isAuthOrganizationPending,
    refetch: refetchAuthOrganization,
  } = useQuery({...authOrganizationQueryOptions(orgSlug), refetchOnWindowFocus: true});

  const nextUri = authConfig && 'nextUri' in authConfig ? authConfig.nextUri : undefined;
  const loginConfig = authConfig && !('nextUri' in authConfig) ? authConfig : undefined;
  const canRegister =
    loginConfig?.canRegister || getOverride('auth:has-signup-form')?.(loginConfig);
  const singleOrganizationSlug = loginConfig?.singleOrganizationSlug;
  const isSingleOrganization = useSingleOrganizationLogin({
    organizationSlug: orgSlug,
    singleOrganizationSlug,
  });

  // An authenticated user may still need to authenticate with an organization's SSO
  // provider before its APIs will grant access. Keep that organization in focus instead
  // of following the generic authenticated-user redirect. Without a provider there is
  // nothing to finish, so the user can sign in with a different account instead.
  const focusedOrgAuth = Boolean(
    orgSlug &&
    nextUri &&
    authOrganization?.provider &&
    !authOrganization.memberAuthenticated
  );
  const showEmailAuth =
    !focusedOrgAuth || (isSingleOrganization && !authOrganization?.ssoRequired);
  const isAuthOrganizationNotFound = isNotFoundError(authOrganizationError);
  const hasAuthOrganizationError = Boolean(
    authOrganizationError && !authOrganization && !isAuthOrganizationNotFound
  );
  const hasInitialAuthConfigError = Boolean(authConfigError && !authConfig);

  // The page stays hidden while this redirect is pending, so both must agree.
  const isRedirectingToNextUri = Boolean(
    nextUri &&
    (!orgSlug || authOrganization?.memberAuthenticated || isAuthOrganizationNotFound)
  );

  useEffect(() => {
    if (nextUri && isRedirectingToNextUri) {
      testableWindowLocation.assign(nextUri);
    }
  }, [isRedirectingToNextUri, nextUri]);

  const navigate = useNavigate();
  const [mfaMethods, setMfaMethods] = useState<MfaMethod[]>();
  const pendingMfaMethods = mfaMethods ?? loginConfig?.pendingMfa?.mfaMethods;
  const organizationSsoOnly =
    authOrganization?.ssoRequired && !authOrganization.authenticated
      ? authOrganization
      : null;
  const [ssoFallbackCode, setSsoFallbackCode] = useState<EmailCodeSent>();
  const [isOrganizationSlugInputVisible, setIsOrganizationSlugInputVisible] =
    useState(false);

  const completeAuthentication = useCallback((result: AuthenticatedResult) => {
    testableWindowLocation.assign(result.nextUri);
  }, []);

  const handleSelectOrganization = useCallback(
    (organizationSlug: string) => {
      navigate({pathname: `/auth/login/${encodeURIComponent(organizationSlug)}/`});
    },
    [navigate]
  );

  const handleClearOrganization = useCallback(() => {
    setIsOrganizationSlugInputVisible(false);
    navigate({pathname: '/auth/login/'});
  }, [navigate]);

  const handleMfaRequired = useCallback(
    (methods: MfaMethod[]) => {
      setMfaMethods(methods);
      navigate(location, {replace: true, state: null});
    },
    [location, navigate]
  );
  const handleAuthResult = useCallback(
    (result: EmailAuthResult) => {
      if (result.status === 'mfa-required') {
        handleMfaRequired(result.methods);
        return;
      }

      completeAuthentication(result);
    },
    [completeAuthentication, handleMfaRequired]
  );

  const requestSsoFallback =
    orgSlug && focusedOrgAuth && authOrganization?.canSkipSso
      ? () => submitSsoFallback(orgSlug, requestedNextUri ?? undefined)
      : undefined;
  const handleSsoFallbackResult = useCallback(
    (result: EmailAuthResult | EmailCodeSent) => {
      if (result.status === 'email-verification-required') {
        setSsoFallbackCode(result);
        return;
      }

      handleAuthResult(result);
    },
    [handleAuthResult]
  );

  const demoLogin = useDemoLogin({
    authOrganization,
    enabled: Boolean(loginConfig && !pendingMfaMethods),
    nextUri: requestedNextUri ?? undefined,
    onAuthResult: handleAuthResult,
  });
  const accountAuthConfig = focusedOrgAuth ? undefined : loginConfig;
  // Only for signed-in users. Logged-out users get their warnings from the auth config,
  // and with SSO the user can still join the organization through its provider.
  const accountWarnings =
    nextUri && !focusedOrgAuth ? (authOrganization?.warnings ?? []) : [];
  const organizationAuthenticationContext = (
    <OrganizationSwitcher
      authOrganization={authOrganization}
      isInputVisible={isOrganizationSlugInputVisible}
      onCancel={() => setIsOrganizationSlugInputVisible(false)}
      onClear={
        focusedOrgAuth || isSingleOrganization ? undefined : handleClearOrganization
      }
      onOpen={() => setIsOrganizationSlugInputVisible(true)}
      onSelect={handleSelectOrganization}
    />
  );

  function getMainState() {
    if (hasInitialAuthConfigError) {
      return 'auth_config_error' as const;
    }

    if (hasAuthOrganizationError) {
      return 'organization_error' as const;
    }

    if (pendingMfaMethods) {
      return 'mfa' as const;
    }

    if (ssoFallbackCode && requestSsoFallback) {
      return 'sso_fallback_code' as const;
    }

    if (organizationSsoOnly) {
      return 'organization_sso' as const;
    }

    return 'login' as const;
  }

  const mainState = getMainState();
  const isLoginRenderable = !(
    isAuthConfigPending ||
    (orgSlug && isAuthOrganizationPending) ||
    demoLogin.isLoading ||
    isRedirectingToNextUri
  );
  useAuthPageLoading(!isLoginRenderable);

  useEffect(() => {
    if (!isLoginRenderable) {
      return;
    }

    const startSession = !hasStartedAnalyticsSession.current;
    hasStartedAnalyticsSession.current = true;
    trackAnalytics(
      'auth.login.rendered',
      {
        organization: null,
        entrypoint: orgSlug ? 'organization' : 'generic',
        state: mainState,
      },
      startSession ? {startSession: true} : undefined
    );
  }, [isLoginRenderable, mainState, orgSlug]);

  if (!isLoginRenderable) {
    return null;
  }

  return (
    <Fragment>
      <Stack position="relative" width="100%" maxWidth="360px" gap="2xl">
        <Heading as="h1" size="3xl" align="center">
          {t('Sign in to Sentry')}
        </Heading>

        {djangoMessages.length > 0 && (
          <Stack gap="md">
            {djangoMessages.map((message, index) => (
              <Alert key={index} variant={getDjangoMessageAlertVariant(message.level)}>
                {message.message}
              </Alert>
            ))}
          </Stack>
        )}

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
                  onClick={() => refetchAuthConfig()}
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
                  onClick={() => refetchAuthOrganization()}
                >
                  {t('Retry')}
                </Button>
              </Stack>
            ) : pendingMfaMethods ? (
              <AccountAuthentication
                authConfig={loginConfig}
                mfaMethods={pendingMfaMethods}
                onCancelMfa={() => {
                  demoLogin.reset();
                  setMfaMethods(undefined);
                }}
                onAuthenticated={completeAuthentication}
                onMfaRequired={handleMfaRequired}
              />
            ) : ssoFallbackCode && requestSsoFallback ? (
              <EmailVerification
                maskedEmail={ssoFallbackCode.maskedEmail}
                requestCode={requestSsoFallback}
                onAuthResult={handleAuthResult}
                onBack={() => setSsoFallbackCode(undefined)}
              />
            ) : organizationSsoOnly ? (
              <RequiredOrganizationSso
                authOrganization={organizationSsoOnly}
                onClear={isSingleOrganization ? undefined : handleClearOrganization}
              />
            ) : (
              <Fragment>
                {accountWarnings.length > 0 && (
                  <SwitchAccountAlert
                    redirectUrl={`${location.pathname}${location.search}`}
                    warnings={accountWarnings}
                  />
                )}
                <AccountAuthentication
                  authConfig={accountAuthConfig}
                  organizationSlug={orgSlug}
                  showEmailAuth={showEmailAuth}
                  onAuthenticated={completeAuthentication}
                  onCancelMfa={() => setMfaMethods(undefined)}
                  onMfaRequired={handleMfaRequired}
                >
                  <AccountAuthentication.Context>
                    {organizationAuthenticationContext}
                  </AccountAuthentication.Context>
                </AccountAuthentication>
                {requestSsoFallback && (
                  <SsoFallback
                    requestFallback={requestSsoFallback}
                    onResult={handleSsoFallbackResult}
                  />
                )}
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

      {(loginConfig?.warning || loginConfig?.loginBannerMarkdown) && (
        <Stack width="100%" gap="md">
          {loginConfig.warning && <Alert variant="warning">{loginConfig.warning}</Alert>}
          {loginConfig.loginBannerMarkdown && (
            <Alert variant="muted">
              <MarkedText text={loginConfig.loginBannerMarkdown} inline />
            </Alert>
          )}
        </Stack>
      )}
    </Fragment>
  );
}

const MotionStack = motion.create(Stack);
