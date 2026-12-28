import {
  Activity,
  Fragment,
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
} from 'react';
import {useTheme} from '@emotion/react';
import {IconArrow} from '@sentry/icons/arrow';
import {useQuery} from '@tanstack/react-query';
import {AnimatePresence, motion, type Variants} from 'motion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {AuthConfig, SignupAttribution, SignupResult} from 'sentry/types/auth';
import type {User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {ApiQueryKey} from 'sentry/utils/api/apiQueryKey';
import type {AuthenticatedResult} from 'sentry/views/authV2/authLogin/types';
import {useAuthLayout} from 'sentry/views/authV2/useAuthLayout';

import {OAuthAuthentication} from './oauthAuthentication';
import {OAuthFlowTransition} from './oauthFlowTransition';
import type {OAuthApplication} from './types';

type Props = Omit<ComponentProps<typeof OAuthAuthentication>, 'footer'> & {
  application: OAuthApplication;
  signupReferrer: 'oauth-authorize' | 'oauth-device';
};

type Step = 'sign-in' | 'register' | 'verify-email' | 'signup-complete';

const SignupForm = OverrideOrDefault({overrideName: 'component:signup-form'});

export function OAuthAccountFlow({
  application,
  authConfig,
  isPreparingConsent,
  onAuthenticated,
  returnTo,
  signupReferrer,
}: Props) {
  const hasSignupForm = getOverride('auth:has-signup-form')?.(authConfig) ?? false;
  const [step, setStep] = useState<Step>('sign-in');
  // Waits for the slide to finish so the padding change doesn't fight the animation.
  const [enteredStep, setEnteredStep] = useState<Step>(step);
  useAuthLayout({topPadding: enteredStep === 'sign-in' ? undefined : '3vh'});

  return (
    <OAuthFlowTransition
      // The email confirmation animates within the signup step so the form keeps its values.
      step={step === 'verify-email' ? 'register' : step}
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
      {(step === 'register' || step === 'verify-email') && (
        <SignupStep
          applicationName={application.name}
          attribution={getSignupAttribution(application, signupReferrer, returnTo)}
          authConfig={authConfig}
          isPendingVerification={step === 'verify-email'}
          onBackToSignIn={() => setStep('sign-in')}
          onComplete={result =>
            setStep('pendingVerification' in result ? 'verify-email' : 'signup-complete')
          }
          onUseDifferentEmail={() => setStep('register')}
          returnTo={returnTo}
        />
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
 * Records which flow and application the signup came from. The page URL keeps only
 * the client ID, since request values like `state` or the device `user_code` aren't attribution.
 */
function getSignupAttribution(
  application: OAuthApplication,
  referrer: string,
  returnTo: string
): SignupAttribution {
  const href = new URL(returnTo, window.location.origin);
  href.search = new URLSearchParams({client_id: application.clientId}).toString();
  return {referrer, href: href.toString(), referrerUrl: document.referrer || undefined};
}

/**
 * Hides the signup form instead of unmounting it while the person confirms their
 * email, so "Use a different email" brings back what they entered.
 */
function SignupStep({
  applicationName,
  attribution,
  authConfig,
  isPendingVerification,
  onBackToSignIn,
  onComplete,
  onUseDifferentEmail,
  returnTo,
}: {
  applicationName: string;
  attribution: SignupAttribution;
  authConfig: AuthConfig;
  isPendingVerification: boolean;
  onBackToSignIn: () => void;
  onComplete: (result: SignupResult) => void;
  onUseDifferentEmail: () => void;
  returnTo: string;
}) {
  const theme = useTheme();
  // Trails `isPendingVerification` so each panel finishes leaving before the next one enters.
  const [isFormHidden, setFormHidden] = useState(false);

  return (
    <Fragment>
      <Activity mode={isFormHidden ? 'hidden' : 'visible'}>
        <MotionStack
          gap="lg"
          inert={isPendingVerification}
          initial={false}
          animate={isPendingVerification || isFormHidden ? 'hidden' : 'visible'}
          variants={signupPanelVariants}
          transition={theme.motion.framer.smooth.moderate}
          onAnimationComplete={definition =>
            definition === 'hidden' && setFormHidden(true)
          }
        >
          <Heading as="h2" size="lg">
            {t('Create your account')}
          </Heading>
          <SignupForm
            attribution={attribution}
            authConfig={authConfig}
            onComplete={onComplete}
            returnTo={returnTo}
            secondaryAction={({isSubmitting}) => (
              <Button
                variant="link"
                size="zero"
                disabled={isSubmitting}
                onClick={onBackToSignIn}
              >
                {t('Back to sign in')}
              </Button>
            )}
          />
        </MotionStack>
      </Activity>
      <AnimatePresence initial={false} onExitComplete={() => setFormHidden(false)}>
        {isPendingVerification && isFormHidden && (
          <MotionStack
            key="pending-verification"
            gap="lg"
            align="center"
            initial={{opacity: 0, y: 12}}
            animate={{opacity: 1, y: 0}}
            exit={{opacity: 0, y: -12}}
            transition={theme.motion.framer.smooth.moderate}
          >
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
              onClick={onUseDifferentEmail}
            >
              {t('Use a different email')}
            </Button>
            {/*
              Known gap, punted for now: the verification link finishes authorization in a
              new tab. Clients that keep their PKCE verifier in tab-scoped storage, such as
              `sessionStorage` in a browser-only app, can't find it when their callback
              loads in that tab, so the token exchange fails and the person has to connect
              again. The fix is for email verification to resume in the tab that started
              it, for example by rechecking the session when this tab regains focus, or by
              verifying with a code entered here.
            */}
            <Text as="p" size="sm" variant="muted" align="center" textWrap="balance">
              {t(
                'The link in your email brings you back to this authorization request. You can close this page now.'
              )}
            </Text>
          </MotionStack>
        )}
      </AnimatePresence>
    </Fragment>
  );
}

// The panel waits below its resting position after leaving, so it enters upward like the confirmation.
const signupPanelVariants = {
  visible: {opacity: 1, y: 0},
  hidden: {opacity: 0, y: -12, transitionEnd: {y: 12}},
} satisfies Variants;

const MotionStack = motion.create(Stack);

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
