import {Activity, Fragment, useEffect, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import {IconArrow} from '@sentry/icons/arrow';
import {
  AnimatePresence,
  motion,
  type AnimationDefinition,
  type Variants,
} from 'motion/react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';

import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t, tct} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import type {SignupResult} from 'sentry/types/auth';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {AuthCritter} from 'sentry/views/authV2/authCritter';
import {useAuthConfig} from 'sentry/views/authV2/authLogin/hooks/useAuthConfig';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {RegistrationForm} from './registrationForm';

const SignupForm = OverrideOrDefault({overrideName: 'component:signup-form'});

export default function AuthRegister() {
  const theme = useTheme();
  const [isPendingVerification, setPendingVerification] = useState(false);
  // Trails `isPendingVerification` so each panel finishes leaving before the next one enters.
  const [isSignupHidden, setSignupHidden] = useState(false);
  const signupPanel = useRef<HTMLDivElement>(null);
  const {termsUrl, privacyUrl} = useStore(
    ConfigStore,
    useShallow(state => ({termsUrl: state.termsUrl, privacyUrl: state.privacyUrl}))
  );
  const {
    data: authConfig,
    isPending: isAuthConfigPending,
    error: authConfigError,
  } = useAuthConfig();
  useAuthPageLoading(isAuthConfigPending);

  const loginConfig = authConfig && !('nextUri' in authConfig) ? authConfig : undefined;
  const hasSignupForm = getOverride('auth:has-signup-form')?.(loginConfig) ?? false;
  const nextUri = authConfig && 'nextUri' in authConfig ? authConfig.nextUri : null;
  useEffect(() => {
    if (nextUri) {
      testableWindowLocation.assign(nextUri);
    }
  }, [nextUri]);
  if (isAuthConfigPending) {
    return null;
  }

  if (nextUri) {
    return null;
  }

  function completeSignup(result: SignupResult) {
    if ('pendingVerification' in result) {
      setPendingVerification(true);
      return;
    }

    testableWindowLocation.assign(result.nextUrl);
  }

  const secondaryAction = (
    <Text as="div" size="sm">
      {tct('Already have an account? [login:Sign in]', {
        login: <Link to="/auth/login/" />,
      })}
    </Text>
  );

  function selectEmail(definition: AnimationDefinition) {
    if (definition !== 'visible') {
      return;
    }
    const email =
      signupPanel.current?.querySelector<HTMLInputElement>('input[type="email"]');
    email?.focus();
    email?.select();
  }

  return (
    <Fragment>
      <Stack
        position="relative"
        width="100%"
        maxWidth={hasSignupForm ? '400px' : '360px'}
        gap="2xl"
      >
        {/* Activity keeps the signup form's state while it is hidden. */}
        <Activity mode={isSignupHidden ? 'hidden' : 'visible'}>
          <MotionContainer
            ref={signupPanel}
            inert={isPendingVerification}
            initial={false}
            animate={isPendingVerification || isSignupHidden ? 'hidden' : 'visible'}
            variants={signupPanelVariants}
            transition={theme.motion.framer.smooth.moderate}
            onAnimationStart={selectEmail}
            onAnimationComplete={definition => {
              if (definition === 'hidden') {
                setSignupHidden(true);
              }
            }}
          >
            <Stack gap="2xl">
              <Heading as="h1" size="3xl" align="center">
                {t('Create your Account')}
              </Heading>

              {authConfigError ? (
                <Alert variant="danger">
                  {t('Unable to load registration. Try again.')}
                </Alert>
              ) : hasSignupForm && loginConfig ? (
                <SignupForm
                  authConfig={loginConfig}
                  onComplete={completeSignup}
                  secondaryAction={secondaryAction}
                />
              ) : loginConfig?.canRegister ? (
                <RegistrationForm
                  hasNewsletter={loginConfig.hasNewsletter}
                  secondaryAction={secondaryAction}
                />
              ) : (
                <Alert variant="warning">{t('Registration is unavailable.')}</Alert>
              )}

              {(termsUrl || privacyUrl) && (
                <Flex justify="center" gap="md" wrap="wrap">
                  {termsUrl && (
                    <ExternalLink href={termsUrl}>{t('Terms of Service')}</ExternalLink>
                  )}
                  {privacyUrl && (
                    <ExternalLink href={privacyUrl}>{t('Privacy Policy')}</ExternalLink>
                  )}
                </Flex>
              )}
            </Stack>
          </MotionContainer>
        </Activity>

        <AnimatePresence initial={false} onExitComplete={() => setSignupHidden(false)}>
          {isPendingVerification && isSignupHidden && (
            <MotionStack
              key="pending-verification"
              gap="2xl"
              initial={{opacity: 0, y: 12}}
              animate={{opacity: 1, y: 0}}
              exit={{opacity: 0, y: -12}}
              transition={theme.motion.framer.smooth.moderate}
            >
              <Heading as="h1" size="3xl" align="center">
                {t('Check Your Email')}
              </Heading>
              <Stack gap="lg" align="center">
                <Text as="p" align="center" textWrap="balance" role="status">
                  {t(
                    'Verify your email to complete your Sentry account and organization creation.'
                  )}
                </Text>
                <Button
                  variant="transparent"
                  icon={<IconArrow direction="left" />}
                  onClick={() => setPendingVerification(false)}
                >
                  {t('Use a different email')}
                </Button>
                <Text as="p" size="sm" variant="muted" align="center" textWrap="balance">
                  {t('You can close this page now.')}
                </Text>
              </Stack>
            </MotionStack>
          )}
        </AnimatePresence>

        {!hasSignupForm && <AuthCritter />}
      </Stack>
    </Fragment>
  );
}

// The panel waits below its resting position after leaving, so it enters upward like the confirmation.
const signupPanelVariants = {
  visible: {opacity: 1, y: 0},
  hidden: {opacity: 0, y: -12, transitionEnd: {y: 12}},
} satisfies Variants;

const MotionContainer = motion.create(Container);
const MotionStack = motion.create(Stack);
