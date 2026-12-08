import {useEffect, useEffectEvent, useState} from 'react';
import * as Sentry from '@sentry/react';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {AuthenticatorIconCarousel} from 'sentry/components/webAuthn/authenticatorIconCarousel';
import {handleSign} from 'sentry/components/webAuthn/handlers';
import {WebAuthnMovedToOtherTabError} from 'sentry/components/webAuthn/tabHandoff';
import {t} from 'sentry/locale';
import {
  type WebAuthnResponse,
  useSecondFactorChallenge,
} from 'sentry/views/authV2/authLogin/hooks/useSecondFactorAuth';

interface WebAuthn2FAMethodProps {
  isActive: boolean;
  isAuthenticating: boolean;
  isProcessing: boolean;
  onRetrySubmission: () => void;
  onSubmit: (response: WebAuthnResponse) => void;
  submissionFailed: boolean;
}

type WebAuthnError = 'unsupported' | 'failed' | 'movedToOtherTab';

export function WebAuthn2FAMethod({
  isActive,
  isAuthenticating,
  isProcessing,
  onRetrySubmission,
  onSubmit,
  submissionFailed,
}: WebAuthn2FAMethodProps) {
  const challenge = useSecondFactorChallenge();
  const {activate, reset} = challenge;
  const [hasActivated, setHasActivated] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<WebAuthnError | null>(null);
  const submitResponse = useEffectEvent(onSubmit);

  useEffect(() => {
    if (!isActive || hasActivated) {
      return;
    }

    // oxlint-disable-next-line react/set-state-in-effect
    setHasActivated(true);
    activate('u2f');
  }, [activate, hasActivated, isActive]);

  useEffect(() => {
    if (!isActive) {
      return;
    }

    return () => {
      reset();
      setHasActivated(false);
    };
  }, [isActive, reset]);

  useEffect(() => {
    if (!isActive || challenge.result?.method !== 'u2f') {
      return;
    }

    // oxlint-disable-next-line react/set-state-in-effect
    setError(null);

    if (!window.PublicKeyCredential) {
      setError('unsupported');
      return;
    }

    const webAuthnChallenge = challenge.result.challenge;
    // Browsers allow only one pending credentials request, so a ceremony left
    // running after this method goes inactive would make the next one fail.
    const controller = new AbortController();

    async function authenticate() {
      try {
        const response = await handleSign(webAuthnChallenge, controller.signal);

        if (controller.signal.aborted) {
          return;
        }

        if (!response) {
          setError('failed');
          return;
        }

        submitResponse(JSON.parse(response) as WebAuthnResponse);
      } catch (caughtError) {
        if (controller.signal.aborted) {
          return;
        }

        if (caughtError instanceof WebAuthnMovedToOtherTabError) {
          setError('movedToOtherTab');
          return;
        }

        Sentry.captureException(caughtError);
        setError('failed');
      }
    }

    void authenticate();

    return () => controller.abort();
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [attempt, challenge.result, isActive]);

  const errorMessage = challenge.errorMessage
    ? challenge.errorMessage
    : error === 'unsupported'
      ? t('This browser does not support passkey authentication.')
      : error === 'failed'
        ? t('Passkey authentication was unsuccessful.')
        : error === 'movedToOtherTab'
          ? t('Authentication started in another tab.')
          : null;

  if (errorMessage || submissionFailed) {
    const retry = submissionFailed
      ? () => {
          onRetrySubmission();
          challenge.reset();
          setHasActivated(false);
        }
      : challenge.errorMessage || error === 'movedToOtherTab'
        ? () => {
            setError(null);
            challenge.reset();
            setHasActivated(false);
          }
        : error === 'failed'
          ? () => {
              setError(null);
              setAttempt(value => value + 1);
            }
          : undefined;

    return (
      <Stack gap="sm" align="center">
        {errorMessage && (
          <Text as="p" variant="danger" align="center">
            {errorMessage}
          </Text>
        )}
        {retry && (
          <Button
            analyticsEventKey="auth.login.retry_clicked"
            analyticsEventName="Auth: Login Retry Clicked"
            analyticsParams={{
              stage: submissionFailed ? 'mfa_verify' : 'mfa_challenge',
              method: 'u2f',
            }}
            disabled={isProcessing}
            size="xs"
            variant="transparent"
            onClick={retry}
          >
            {error === 'movedToOtherTab'
              ? t('Authenticate here instead')
              : t('Try again')}
          </Button>
        )}
      </Stack>
    );
  }

  return (
    <Stack gap="lg" align="center">
      <AuthenticatorIconCarousel isActive={isActive} />
      <Text as="p" align="center">
        {isAuthenticating
          ? t('Authorizing...')
          : t('Waiting for passkey, biometric, or hardware key')}
      </Text>
    </Stack>
  );
}
