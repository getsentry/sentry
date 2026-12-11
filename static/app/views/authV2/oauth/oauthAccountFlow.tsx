import {
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {AuthConfig} from 'sentry/types/auth';
import type {User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {ApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {OrganizationCard} from 'sentry/views/authV2/authLogin/components/organizationCard';
import {OrganizationSlugInput} from 'sentry/views/authV2/authLogin/components/organizationSlugInput';
import {OrganizationSsoButton} from 'sentry/views/authV2/authLogin/components/organizationSsoButton';
import {useAuthOrganization} from 'sentry/views/authV2/authLogin/hooks/useAuthOrganization';
import type {AuthenticatedResult} from 'sentry/views/authV2/authLogin/types';
import {useAuthLayout} from 'sentry/views/authV2/useAuthLayout';

import {getSignupHref, OAuthAuthentication} from './oauthAuthentication';
import {OAuthFlowTransition} from './oauthFlowTransition';

type Props = Omit<ComponentProps<typeof OAuthAuthentication>, 'footer'>;

type Step = 'sign-in' | 'register' | 'join' | 'verify-email' | 'signup-complete';

const SignupForm = OverrideOrDefault({overrideName: 'component:signup-form'});

export function OAuthAccountFlow({
  authConfig,
  isPreparingConsent,
  onAuthenticated,
  returnTo,
}: Props) {
  const hasSignupForm = getOverride('auth:has-signup-form')?.(authConfig) ?? false;
  const [step, setStep] = useState<Step>('sign-in');
  // Waits for the slide to finish so the padding change doesn't fight the animation.
  const [enteredStep, setEnteredStep] = useState<Step>(step);
  useAuthLayout({
    topPadding: enteredStep === 'sign-in' || enteredStep === 'join' ? undefined : '3vh',
  });

  const backToSignIn = (
    <Button variant="link" size="zero" onClick={() => setStep('sign-in')}>
      {t('Back to sign in')}
    </Button>
  );

  return (
    <OAuthFlowTransition
      step={step}
      direction={step === 'sign-in' ? 'left' : 'right'}
      onEntered={() => setEnteredStep(step)}
    >
      {step === 'sign-in' && (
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
              hasSignupForm || authConfig.canRegister ? (
                <SignInFooter
                  authConfig={authConfig}
                  hasSignupForm={hasSignupForm}
                  returnTo={returnTo}
                  onCreateAccount={() => setStep('register')}
                  onJoinOrganization={() => setStep('join')}
                />
              ) : undefined
            }
          />
        </Stack>
      )}
      {step === 'register' && (
        <Stack gap="lg">
          <Heading as="h2" size="lg">
            {t('Create your account')}
          </Heading>
          <SignupForm
            authConfig={authConfig}
            onComplete={result =>
              setStep(
                'pendingVerification' in result ? 'verify-email' : 'signup-complete'
              )
            }
            returnTo={returnTo}
            secondaryAction={backToSignIn}
          />
        </Stack>
      )}
      {step === 'join' && (
        <JoinOrganization returnTo={returnTo} onCancel={() => setStep('sign-in')} />
      )}
      {(step === 'verify-email' || step === 'signup-complete') && (
        <SignupSession
          authConfig={authConfig}
          needsVerification={step === 'verify-email'}
          onAuthenticated={onAuthenticated}
          onRestartSignup={() => setStep('register')}
          returnTo={returnTo}
          backToSignIn={backToSignIn}
        />
      )}
    </OAuthFlowTransition>
  );
}

function SignInFooter({
  authConfig,
  hasSignupForm,
  onCreateAccount,
  onJoinOrganization,
  returnTo,
}: {
  authConfig: AuthConfig;
  hasSignupForm: boolean;
  onCreateAccount: () => void;
  onJoinOrganization: () => void;
  returnTo: string;
}) {
  const signupHref = getSignupHref(authConfig, returnTo);
  const createAccount = hasSignupForm ? (
    <Button variant="link" size="zero" onClick={onCreateAccount}>
      {t('Create an account')}
    </Button>
  ) : signupHref ? (
    <ExternalLink href={signupHref} openInNewTab={false}>
      {t('Create an account')}
    </ExternalLink>
  ) : null;

  return (
    <Text as="div" align="center" size="sm">
      {authConfig.canRegister
        ? tct('[create:Create an account] or [join:Join an Organization]', {
            create: createAccount,
            join: (
              <Button variant="link" size="zero" onClick={onJoinOrganization}>
                {t('Join an Organization')}
              </Button>
            ),
          })
        : createAccount}
    </Text>
  );
}

function JoinOrganization({
  onCancel,
  returnTo,
}: {
  onCancel: () => void;
  returnTo: string;
}) {
  const [organizationSlug, setOrganizationSlug] = useState<string>();
  const {data: organization} = useAuthOrganization(organizationSlug);

  return (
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
        <OrganizationSlugInput onCancel={onCancel} onSelect={setOrganizationSlug} />
      )}
      <Text as="p" size="sm" variant="muted">
        {t(
          'If you have an invitation, open the link in your email. Otherwise, ask your organization admin for one.'
        )}
      </Text>
      <Button variant="link" size="zero" onClick={onCancel}>
        {t('Back to sign in')}
      </Button>
    </Stack>
  );
}

function SignupSession({
  authConfig,
  backToSignIn,
  needsVerification,
  onAuthenticated,
  onRestartSignup,
  returnTo,
}: {
  authConfig: AuthConfig;
  backToSignIn: ReactNode;
  needsVerification: boolean;
  onAuthenticated: (result: AuthenticatedResult, config: AuthConfig) => void;
  onRestartSignup: () => void;
  returnTo: string;
}) {
  const sessionKey = useId();
  const hasResumed = useRef(false);
  const sessionOptions = apiOptions.as<User>()('/auth/', {
    staleTime: 0,
    allowAuthError: true,
  });
  const baseQueryKey: ApiQueryKey = sessionOptions.queryKey;
  const session = useQuery({
    ...sessionOptions,
    // A key of its own keeps other `/auth/` observers from answering this check
    // with a session from before the signup.
    queryKey: [...baseQueryKey, {sessionKey}] as const,
    refetchOnWindowFocus: true,
    retry: false,
  });

  const user = session.isSuccess && !session.isFetching ? session.data : undefined;

  useEffect(() => {
    if (!user || hasResumed.current) {
      return;
    }

    hasResumed.current = true;
    onAuthenticated({user, nextUri: returnTo}, authConfig);
  }, [authConfig, onAuthenticated, returnTo, user]);

  const isChecking = session.isFetching || user !== undefined;
  // The session endpoint returns 400 while the browser is still signed out.
  const isSignedOut =
    session.error instanceof RequestError && session.error.status === 400;
  const hasCheckFailed =
    session.isError && !session.isFetching && !(needsVerification && isSignedOut);

  if (!needsVerification) {
    return (
      <Stack gap="lg" align="start">
        <Heading as="h2" size="lg">
          {t('Account created')}
        </Heading>
        {isChecking && (
          <Text as="p" role="status" size="sm" variant="muted">
            {t('Checking your sign-in…')}
          </Text>
        )}
        {hasCheckFailed && <CheckFailedAlert />}
        {!user && backToSignIn}
      </Stack>
    );
  }

  return (
    <Stack gap="lg" align="start">
      <Heading as="h2" size="lg">
        {t('Check your email')}
      </Heading>
      <Text as="p" role="status" textWrap="balance">
        {isChecking
          ? t('Checking email verification…')
          : t(
              'Verify your email to complete your Sentry account and organization creation.'
            )}
      </Text>
      {hasCheckFailed && <CheckFailedAlert />}
      {!user && (
        <Button
          variant="transparent"
          icon={<IconArrow direction="left" />}
          onClick={onRestartSignup}
        >
          {t('Use a different email')}
        </Button>
      )}
      <Text as="p" size="sm" variant="muted" textWrap="balance">
        {t('Open the link in this browser to return to this authorization request.')}
      </Text>
    </Stack>
  );
}

function CheckFailedAlert() {
  return (
    <Alert role="alert" variant="danger">
      {t('Could not check your sign-in. Switch away and return to this tab to retry.')}
    </Alert>
  );
}
