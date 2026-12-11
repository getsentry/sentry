import {useEffect, useId, useRef, useState, type ComponentProps} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {AuthConfig} from 'sentry/types/auth';
import type {User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {ApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import type {AuthenticatedResult} from 'sentry/views/authV2/authLogin/types';
import {useAuthLayout} from 'sentry/views/authV2/useAuthLayout';

import {OAuthAuthentication} from './oauthAuthentication';
import {OAuthFlowTransition} from './oauthFlowTransition';

type Props = Omit<ComponentProps<typeof OAuthAuthentication>, 'footer'> & {
  applicationName: string;
};

type Step = 'sign-in' | 'register' | 'verify-email' | 'signup-complete';

const SignupForm = OverrideOrDefault({overrideName: 'component:signup-form'});

export function OAuthAccountFlow({
  applicationName,
  authConfig,
  isPreparingConsent,
  onAuthenticated,
  returnTo,
}: Props) {
  const hasSignupForm = getOverride('auth:has-signup-form')?.(authConfig) ?? false;
  const [step, setStep] = useState<Step>('sign-in');
  // Waits for the slide to finish so the padding change doesn't fight the animation.
  const [enteredStep, setEnteredStep] = useState<Step>(step);
  useAuthLayout({topPadding: enteredStep === 'sign-in' ? undefined : '3vh'});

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
              hasSignupForm ? (
                <Text as="div" align="center" size="sm">
                  <Button variant="link" size="zero" onClick={() => setStep('register')}>
                    {t('Create an account')}
                  </Button>
                </Text>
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
            secondaryAction={
              <Button variant="link" size="zero" onClick={() => setStep('sign-in')}>
                {t('Back to sign in')}
              </Button>
            }
          />
        </Stack>
      )}
      {step === 'verify-email' && (
        <Stack gap="lg" align="center">
          <Heading as="h2" size="lg" align="center">
            {t('Check your email')}
          </Heading>
          <Text as="p" role="status" align="center" textWrap="balance">
            {tct('Confirm your email to finish authorizing [application].', {
              application: <strong>{applicationName}</strong>,
            })}
          </Text>
          <Button
            variant="transparent"
            icon={<IconArrow direction="left" />}
            onClick={() => setStep('register')}
          >
            {t('Use a different email')}
          </Button>
          <Text as="p" size="sm" variant="muted" align="center" textWrap="balance">
            {t(
              'The link in your email brings you back to this authorization request. You can close this page now.'
            )}
          </Text>
        </Stack>
      )}
      {step === 'signup-complete' && (
        <SignupComplete
          authConfig={authConfig}
          onAuthenticated={onAuthenticated}
          returnTo={returnTo}
        />
      )}
    </OAuthFlowTransition>
  );
}

/**
 * Signup without email verification signs the browser in, so resume consent with
 * the new session.
 */
function SignupComplete({
  authConfig,
  onAuthenticated,
  returnTo,
}: {
  authConfig: AuthConfig;
  onAuthenticated: (result: AuthenticatedResult, config: AuthConfig) => void;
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
    retry: false,
  });

  const user = session.isSuccess ? session.data : undefined;

  useEffect(() => {
    if (!user || hasResumed.current) {
      return;
    }

    hasResumed.current = true;
    onAuthenticated({user, nextUri: returnTo}, authConfig);
  }, [authConfig, onAuthenticated, returnTo, user]);

  return (
    <Stack gap="lg" align="start">
      <Heading as="h2" size="lg">
        {t('Account created')}
      </Heading>
      {session.isError ? (
        <Stack gap="md" align="start">
          <Alert role="alert" variant="danger">
            {t('Could not check your sign-in.')}
          </Alert>
          <Button size="sm" onClick={() => void session.refetch()}>
            {t('Try again')}
          </Button>
        </Stack>
      ) : (
        <Text as="p" role="status" size="sm" variant="muted">
          {t('Checking your sign-in…')}
        </Text>
      )}
    </Stack>
  );
}
