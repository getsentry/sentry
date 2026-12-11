import {Fragment, useCallback, useEffect, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import type {AuthConfig} from 'sentry/types/auth';
import {trackAnalytics} from 'sentry/utils/analytics';
import {MarkedText} from 'sentry/utils/marked/markedText';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useParams} from 'sentry/utils/useParams';
import {getSignupPreviewCaptcha} from 'sentry/views/authV2/authRegister/getSignupPreviewCaptcha';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {AuthLoginContent, type AuthLoginState} from './components/authLoginContent';
import {authConfigQueryOptions} from './hooks/useAuthConfig';
import {
  authOrganizationQueryOptions,
  type AuthOrganization,
} from './hooks/useAuthOrganization';
import {useDemoLogin} from './hooks/useDemoLogin';
import type {EmailAuthResult} from './hooks/useEmailAuth';
import {useSingleOrganizationLogin} from './hooks/useSingleOrganizationLogin';
import type {AuthenticatedResult, MfaMethod} from './types';

/**
 * Finishing a login, or handing off to the second factor. MFA methods can come
 * from the server (a half-finished login) or from a result in this session.
 */
function useAuthResultHandling(loginConfig: AuthConfig | undefined) {
  const navigate = useNavigate();
  const location = useLocation();
  const [mfaMethods, setMfaMethods] = useState<MfaMethod[]>();
  const pendingMfaMethods = mfaMethods ?? loginConfig?.pendingMfa?.mfaMethods;

  const completeAuthentication = useCallback((result: AuthenticatedResult) => {
    testableWindowLocation.assign(result.nextUri);
  }, []);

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

  return {
    completeAuthentication,
    handleAuthResult,
    handleMfaRequired,
    pendingMfaMethods,
    setMfaMethods,
  };
}

/** The organization picker: choosing, clearing and the slug input toggle. */
function useOrganizationSwitching() {
  const navigate = useNavigate();
  const [isOrganizationSlugInputVisible, setIsOrganizationSlugInputVisible] =
    useState(false);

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

  return {
    handleClearOrganization,
    handleSelectOrganization,
    isOrganizationSlugInputVisible,
    setIsOrganizationSlugInputVisible,
  };
}

/** One analytics session per mount, one render event per visible state. */
function useTrackLoginRendered({
  isLoginRenderable,
  mainState,
  orgSlug,
}: {
  isLoginRenderable: boolean;
  mainState: AuthLoginState;
  orgSlug: string | undefined;
}) {
  const hasStartedAnalyticsSession = useRef(false);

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
}

/**
 * An authenticated user has nothing left to do on this page once their session
 * covers the organization in the route, or the organization does not exist.
 */
function isAuthenticatedForRoute({
  isAuthOrganizationNotFound,
  isMemberAuthenticated,
  orgSlug,
}: {
  isAuthOrganizationNotFound: boolean;
  isMemberAuthenticated: boolean | undefined;
  orgSlug: string | undefined;
}) {
  return !orgSlug || isMemberAuthenticated || isAuthOrganizationNotFound;
}

function useRedirectAuthenticatedUserToNextUri({
  authOrganization,
  isAuthOrganizationNotFound,
  nextUri,
  orgSlug,
}: {
  authOrganization: AuthOrganization | undefined;
  isAuthOrganizationNotFound: boolean;
  nextUri: string | undefined;
  orgSlug: string | undefined;
}) {
  useEffect(() => {
    if (
      nextUri &&
      isAuthenticatedForRoute({
        isAuthOrganizationNotFound,
        isMemberAuthenticated: authOrganization?.memberAuthenticated,
        orgSlug,
      })
    ) {
      testableWindowLocation.assign(nextUri);
    }
  }, [
    authOrganization?.memberAuthenticated,
    isAuthOrganizationNotFound,
    nextUri,
    orgSlug,
  ]);
}

export default function AuthLogin() {
  const location = useLocation();
  const {orgSlug} = useParams<{orgSlug?: string}>();
  const requestedNextUri =
    typeof location.query.next === 'string' ? location.query.next : undefined;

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
    loginConfig?.canRegister ||
    getSignupPreviewCaptcha(loginConfig?.signupCaptcha) !== null;
  const isAuthOrganizationNotFound = isNotFoundError(authOrganizationError);
  const hasAuthOrganizationError = Boolean(
    authOrganizationError && !authOrganization && !isAuthOrganizationNotFound
  );
  const hasInitialAuthConfigError = Boolean(authConfigError && !authConfig);

  // Single-organization deployments pin the route to the only organization.
  const isSingleOrganization = useSingleOrganizationLogin({
    organizationSlug: orgSlug,
    singleOrganizationSlug: loginConfig?.singleOrganizationSlug,
  });

  useRedirectAuthenticatedUserToNextUri({
    authOrganization,
    isAuthOrganizationNotFound,
    nextUri,
    orgSlug,
  });

  const {
    completeAuthentication,
    handleAuthResult,
    handleMfaRequired,
    pendingMfaMethods,
    setMfaMethods,
  } = useAuthResultHandling(loginConfig);

  // Demo organizations sign in without credentials.
  const demoLogin = useDemoLogin({
    authOrganization,
    enabled: Boolean(loginConfig && !pendingMfaMethods),
    nextUri: requestedNextUri,
    onAuthResult: handleAuthResult,
  });

  const {
    handleClearOrganization,
    handleSelectOrganization,
    isOrganizationSlugInputVisible,
    setIsOrganizationSlugInputVisible,
  } = useOrganizationSwitching();

  // An authenticated user may still need to authenticate with an organization's SSO
  // provider before its APIs will grant access. Keep that organization in focus instead
  // of following the generic authenticated-user redirect. Without a provider there is
  // nothing to focus on, so the user can sign in with a different account.
  const focusedOrgAuth = Boolean(
    orgSlug &&
    nextUri &&
    authOrganization?.provider &&
    !authOrganization.memberAuthenticated
  );
  const showEmailAuth =
    !focusedOrgAuth || (isSingleOrganization && !authOrganization?.ssoRequired);
  const organizationSsoOnly =
    authOrganization?.ssoRequired && !authOrganization.authenticated
      ? authOrganization
      : null;
  const accountAuthConfig = focusedOrgAuth ? undefined : loginConfig;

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
    (nextUri &&
      isAuthenticatedForRoute({
        isAuthOrganizationNotFound,
        isMemberAuthenticated: authOrganization?.memberAuthenticated,
        orgSlug,
      }))
  );
  useAuthPageLoading(!isLoginRenderable);
  useTrackLoginRendered({isLoginRenderable, mainState, orgSlug});

  if (!isLoginRenderable) {
    return null;
  }

  return (
    <Fragment>
      <AuthLoginContent
        accountAuthConfig={accountAuthConfig}
        authOrganization={authOrganization}
        canRegister={canRegister}
        hasAuthOrganizationError={hasAuthOrganizationError}
        hasInitialAuthConfigError={hasInitialAuthConfigError}
        isAuthConfigFetching={isAuthConfigFetching}
        isAuthOrganizationFetching={isAuthOrganizationFetching}
        isOrganizationSlugInputVisible={isOrganizationSlugInputVisible}
        loginConfig={loginConfig}
        mainState={mainState}
        organizationSlug={orgSlug}
        organizationSsoOnly={organizationSsoOnly}
        pendingMfaMethods={pendingMfaMethods}
        showEmailAuth={showEmailAuth}
        onAuthenticated={completeAuthentication}
        onCancelMfa={() => setMfaMethods(undefined)}
        onCancelPendingMfa={() => {
          demoLogin.reset();
          setMfaMethods(undefined);
        }}
        onClearOrganization={
          focusedOrgAuth || isSingleOrganization ? undefined : handleClearOrganization
        }
        onClearOrganizationSso={
          isSingleOrganization ? undefined : handleClearOrganization
        }
        onCloseOrganizationSlugInput={() => setIsOrganizationSlugInputVisible(false)}
        onMfaRequired={handleMfaRequired}
        onOpenOrganizationSlugInput={() => setIsOrganizationSlugInputVisible(true)}
        onRetryAuthConfig={() => refetchAuthConfig()}
        onRetryAuthOrganization={() => refetchAuthOrganization()}
        onSelectOrganization={handleSelectOrganization}
      />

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
