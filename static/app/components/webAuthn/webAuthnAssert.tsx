import {useCallback, useEffect, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';
import noop from 'lodash/noop';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {ChallengeData} from 'sentry/types/auth';

import {AuthenticatorIconCarousel} from './authenticatorIconCarousel';
import {handleSign} from './handlers';
import {WebAuthnMovedToOtherTabError} from './tabHandoff';

interface WebAuthnParams {
  challenge: string;
  response: string;
}

export interface WebAuthnAssertProps {
  challengeData: ChallengeData;
  mode?: 'signin' | 'sudo';
  /**
   * Callback for when the webAuthn flow is completed.
   *
   * When this handler is not set, this component will submit the form this
   * component is within.
   */
  onWebAuthn?: (result: WebAuthnParams) => void;
}

type ResponseError =
  | 'UNKNOWN_ERROR'
  | 'DEVICE_ERROR'
  | 'UNKNOWN_DEVICE'
  | 'BAD_APPID'
  | 'MOVED_TO_OTHER_TAB';

/**
 * Extracts response error from bubbled up API errors typically when making
 * API calls with the challenge response.
 */
function getResponseError(err: any): ResponseError {
  if (!err.metaData) {
    return 'DEVICE_ERROR';
  }

  if (err.metaData.type === 'BAD_REQUEST') {
    return 'BAD_APPID';
  }

  if (err.metaData.type === 'DEVICE_INELIGIBLE') {
    return 'UNKNOWN_DEVICE';
  }

  return 'UNKNOWN_ERROR';
}

export function WebAuthnAssert({
  onWebAuthn,
  challengeData,
  mode = 'signin',
}: WebAuthnAssertProps) {
  const isSupported = !!window.PublicKeyCredential;
  const challenge = JSON.stringify(challengeData);

  const inputRef = useRef<HTMLInputElement>(null);

  const [activated, setActivated] = useState(false);
  const [response, setResponse] = useState<string | null>(null);
  const [error, setError] = useState<ResponseError | null>(null);

  const triggerWebAuthn = useCallback(async () => {
    setActivated(false);
    setError(null);

    try {
      const webAuthnResponse = await handleSign(challengeData);
      setResponse(webAuthnResponse);

      if (!webAuthnResponse) {
        setError('DEVICE_ERROR');
        return;
      }

      setActivated(true);
      onWebAuthn?.({response: webAuthnResponse, challenge});
    } catch (err) {
      if (err instanceof WebAuthnMovedToOtherTabError) {
        setError('MOVED_TO_OTHER_TAB');
        return;
      }

      // XXX(epurkhiser): Not a great interface, but we handle exceptions
      // bubbled up through the onWebAuthn handler. These typically come back
      // from the auth API.
      setError(getResponseError(err));
      setActivated(false);

      // we want to know what is happening here. There are some indicators that
      // users are getting errors that should not happen through the regular
      // webauthn flow.
      Sentry.captureException(err);
    }
  }, [onWebAuthn, challenge, challengeData]);

  // XXX(epurkhiser): Janky, but the way this component is implemented for
  // legacy reasons is that the parent form (not part of this component) is
  // submitted once the response is set.
  const shouldSubmitForm = !onWebAuthn && response !== null;

  useEffect(() => {
    if (shouldSubmitForm && inputRef.current?.form) {
      const form = inputRef.current.form;
      // Use requestSubmit() to fire the 'submit' event, allowing the global
      // CSRF sync listener in auth.html to update the token for multi-tab scenarios.
      // Falls back to submit() for Safari 15 (requestSubmit added in Safari 16).
      if (form.requestSubmit) {
        form.requestSubmit();
      } else {
        form.submit();
      }
    }
  }, [shouldSubmitForm]);

  // Trigger the webAuthn flow immediately
  useEffect(() => {
    if (!isSupported) {
      return noop;
    }

    // Trigger immedialtey if the browser has focus
    if (document.hasFocus()) {
      // oxlint-disable-next-line react/set-state-in-effect
      triggerWebAuthn();
      return noop;
    }

    // Trigger webauthn once the browser is focused. Browsers like safari do
    // not like it if the navigator.credentials APIs are used without focus.
    window.addEventListener('focus', triggerWebAuthn, {once: true});
    return () => window.removeEventListener('focus', triggerWebAuthn);
  }, [isSupported, triggerWebAuthn]);

  if (!isSupported && mode === 'sudo') {
    return null;
  }

  if (!isSupported) {
    return <UnsupportedError />;
  }

  if (error) {
    return <AuthenticatorError error={error} triggerWebAuthn={triggerWebAuthn} />;
  }

  return (
    <Stack gap="2xl" align="center" padding="2xl 0" marginBottom="xl">
      <AuthenticatorIconCarousel isActive />
      <Text>
        {activated
          ? t('Authorizing...')
          : t('Waiting for passkey, biometric, or hardware key')}
      </Text>

      <input type="hidden" name="challenge" value={challenge} />
      <input type="hidden" name="response" value={response ?? ''} ref={inputRef} />
    </Stack>
  );
}

interface AuthenticatorErrorProps {
  error: ResponseError;
  triggerWebAuthn: () => void;
}

function AuthenticatorError({error, triggerWebAuthn}: AuthenticatorErrorProps) {
  const supportEmail = ConfigStore.get('supportEmail');

  const errorMessages: Record<ResponseError, React.ReactNode> = {
    UNKNOWN_ERROR: t('There was an unknown problem, please try again.'),
    DEVICE_ERROR: t('Your authentication reported an error.'),
    UNKNOWN_DEVICE: t('The device or passkey you used for sign-in is unknown.'),
    BAD_APPID: tct(
      'The Sentry server administrator modified the device registrations. You need to remove and re-add the device or passkey. Use a different sign-in method or contact [supportEmail:support] for assistance.',
      {supportEmail: <ExternalLink href={`mailTo:${supportEmail}`} />}
    ),
    MOVED_TO_OTHER_TAB: t('Authentication started in another tab.'),
  };

  const isMovedToOtherTab = error === 'MOVED_TO_OTHER_TAB';

  const retry = (
    <Button size="xs" onClick={triggerWebAuthn}>
      {isMovedToOtherTab ? t('Authenticate here instead') : t('Try Again')}
    </Button>
  );

  return (
    <AlertContainer>
      <Alert variant={isMovedToOtherTab ? 'info' : 'danger'} trailingItems={retry}>
        {errorMessages[error]}
      </Alert>
    </AlertContainer>
  );
}

function UnsupportedError() {
  return (
    <AlertContainer>
      <Alert variant="warning">
        {t(
          'Your browser does not support WebAuthn (passkey). You need to use a different two-factor method or switch to a browser that supports it (Google Chrome or Microsoft Edge).'
        )}
      </Alert>
    </AlertContainer>
  );
}

function AlertContainer({children}: {children: React.ReactNode}) {
  return (
    <Container padding="2xl 0" margin="0 0 xl 0">
      {children}
    </Container>
  );
}
