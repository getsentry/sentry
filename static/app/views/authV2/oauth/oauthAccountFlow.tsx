import {
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactElement,
} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {ApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {OrganizationCard} from 'sentry/views/authV2/authLogin/components/organizationCard';
import {OrganizationSlugInput} from 'sentry/views/authV2/authLogin/components/organizationSlugInput';
import {OrganizationSsoButton} from 'sentry/views/authV2/authLogin/components/organizationSsoButton';
import {useAuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';
import {useAuthLayout} from 'sentry/views/authV2/useAuthLayout';

import {OAuthAuthentication} from './oauthAuthentication';
import {OAuthFlowTransition} from './oauthFlowTransition';

type Props = Omit<ComponentProps<typeof OAuthAuthentication>, 'footer'>;

const SignupForm = OverrideOrDefault({overrideName: 'component:signup-form'});

export function OAuthAccountFlow({
  authConfig,
  isPreparingConsent,
  onAuthenticated,
  returnTo,
}: Props) {
  const hasSignupForm = getOverride('auth:has-signup-form')?.(authConfig) ?? false;
  const [step, setStep] = useState<
    'sign-in' | 'register' | 'join' | 'verify-email' | 'signup-complete'
  >('sign-in');
  const [enteredStep, setEnteredStep] = useState(step);
  useAuthLayout({
    topPadding:
      enteredStep === 'register' ||
      enteredStep === 'verify-email' ||
      enteredStep === 'signup-complete'
        ? '3vh'
        : undefined,
  });
  const [organizationSlug, setOrganizationSlug] = useState<string>();
  const needsVerification = step === 'verify-email';
  const isCompletingSignup = needsVerification || step === 'signup-complete';
  const signupSessionKey = useId();
  const hasResumedSignup = useRef(false);
  const signupSessionOptions = apiOptions.as<User>()('/auth/', {
    staleTime: 0,
    allowAuthError: true,
  });
  const queryKey: ApiQueryKey = signupSessionOptions.queryKey;
  const signupSession = useQuery({
    ...signupSessionOptions,
    // Scope this check to the signup flow so it uses the browser's current session.
    queryKey: [...queryKey, {signupSessionKey}] as const,
    enabled: isCompletingSignup,
    refetchOnWindowFocus: true,
    retry: false,
  });
  const {data: organization} = useAuthOrganization(
    step === 'join' ? organizationSlug : undefined
  );

  const signedUpUser =
    isCompletingSignup && signupSession.isSuccess && !signupSession.isFetching
      ? signupSession.data
      : undefined;

  useEffect(() => {
    if (!signedUpUser || hasResumedSignup.current) {
      return;
    }

    hasResumedSignup.current = true;
    onAuthenticated({user: signedUpUser, nextUri: returnTo}, authConfig);
  }, [authConfig, onAuthenticated, returnTo, signedUpUser]);

  const backToSignIn = (
    <Button variant="link" size="zero" onClick={() => setStep('sign-in')}>
      {t('Back to sign in')}
    </Button>
  );

  let content: ReactElement;
  if (isCompletingSignup) {
    // The session endpoint returns 400 while the browser is still signed out.
    const isAwaitingVerification =
      needsVerification &&
      signupSession.error instanceof RequestError &&
      signupSession.error.status === 400;
    const checkingMessage = needsVerification
      ? t('Checking email verification…')
      : t('Checking your sign-in…');
    const pendingMessage = needsVerification
      ? t(
          'Your registration is pending email verification. Open the link in your email in this browser to return to the authorization request.'
        )
      : null;

    content = (
      <Stack gap="lg" align="start">
        <Heading as="h2" size="lg">
          {needsVerification ? t('Check your email') : t('Account created')}
        </Heading>
        <Text as="p" role="status" size="sm" variant="muted">
          {signupSession.isFetching || signedUpUser ? checkingMessage : pendingMessage}
        </Text>
        {signupSession.isError &&
          !signupSession.isFetching &&
          !isAwaitingVerification && (
            <Alert role="alert" variant="danger">
              {t(
                'Could not check your sign-in. Switch away and return to this tab to retry.'
              )}
            </Alert>
          )}
        {!signedUpUser && backToSignIn}
      </Stack>
    );
  } else if (step === 'register' && hasSignupForm) {
    content = (
      <Stack gap="lg">
        <Heading as="h2" size="lg">
          {t('Create your account')}
        </Heading>
        <SignupForm
          authConfig={authConfig}
          onComplete={result =>
            setStep('pendingVerification' in result ? 'verify-email' : 'signup-complete')
          }
          returnTo={returnTo}
          secondaryAction={backToSignIn}
        />
      </Stack>
    );
  } else if (step === 'join' && authConfig.canRegister) {
    content = (
      <Stack gap="lg">
        <Heading as="h2" size="lg">
          {t('Join an existing organization')}
        </Heading>
        {organization ? (
          <OrganizationCard
            authOrganization={organization}
            onClear={() => setOrganizationSlug(undefined)}
            action={
              <OrganizationSsoButton
                authOrganization={organization}
                ssoFormAction={`/auth/login/${encodeURIComponent(organization.organization.slug)}/?next=${encodeURIComponent(returnTo)}`}
              />
            }
          />
        ) : (
          <OrganizationSlugInput
            onCancel={() => setStep('sign-in')}
            onSelect={setOrganizationSlug}
          />
        )}
        <Text as="p" size="sm" variant="muted">
          {t(
            'If you have an invitation, open the link in your email. Otherwise, ask your organization admin for one.'
          )}
        </Text>
        <Button
          variant="link"
          size="zero"
          onClick={() => {
            setOrganizationSlug(undefined);
            setStep('sign-in');
          }}
        >
          {t('Back to sign in')}
        </Button>
      </Stack>
    );
  } else {
    const createAccount = hasSignupForm ? (
      <Button variant="link" size="zero" onClick={() => setStep('register')}>
        {t('Create an account')}
      </Button>
    ) : null;
    const joinOrganization = authConfig.canRegister ? (
      <Button variant="link" size="zero" onClick={() => setStep('join')}>
        {t('Join an Organization')}
      </Button>
    ) : null;

    content = (
      <Stack gap="lg">
        <Text as="p" size="sm" variant="muted" align="left">
          {t('Sign in to authorize this application…')}
        </Text>
        <OAuthAuthentication
          authConfig={authConfig}
          isPreparingConsent={isPreparingConsent}
          onAuthenticated={onAuthenticated}
          returnTo={returnTo}
          footer={
            isPreparingConsent || createAccount || joinOrganization
              ? signupLink => {
                  if (isPreparingConsent) {
                    return null;
                  }

                  const signupAction = createAccount ?? signupLink;
                  return (
                    <Text as="div" align="center" size="sm">
                      {signupAction && joinOrganization
                        ? tct(
                            '[create:Create an account] or [join:Join an Organization]',
                            {create: signupAction, join: joinOrganization}
                          )
                        : (signupAction ?? joinOrganization)}
                    </Text>
                  );
                }
              : undefined
          }
        />
      </Stack>
    );
  }

  return (
    <OAuthFlowTransition
      step={step}
      direction={step === 'sign-in' ? 'left' : 'right'}
      onEntered={() => setEnteredStep(step)}
    >
      {content}
    </OAuthFlowTransition>
  );
}
