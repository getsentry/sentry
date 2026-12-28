import {useEffect, useState} from 'react';
import {IconArrow} from '@sentry/icons/arrow';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {OTPInput} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {
  type EmailAuthCredentials,
  type EmailAuthResult,
  useEmailAuth,
  useEmailVerification,
} from 'sentry/views/authV2/authLogin/hooks/useEmailAuth';

const RESEND_COOLDOWN_SECONDS = 30;

interface EmailVerificationProps {
  credentials: EmailAuthCredentials;
  maskedEmail: string;
  onAuthResult: (result: EmailAuthResult) => void;
  onBack: () => void;
  organizationSlug?: string;
}

export function EmailVerification({
  credentials,
  maskedEmail,
  onAuthResult,
  onBack,
  organizationSlug,
}: EmailVerificationProps) {
  const verification = useEmailVerification();
  // Submitting the credentials again sends a new code
  const resend = useEmailAuth(organizationSlug);
  const [hasResent, setHasResent] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(RESEND_COOLDOWN_SECONDS);
  // Remounting the input empties and focuses it
  const [inputKey, setInputKey] = useState(0);
  const isProcessing =
    verification.isPending || Boolean(verification.result) || resend.isPending;

  useEffect(() => {
    if (resendCooldown === 0) {
      return;
    }

    const timeout = window.setTimeout(() => setResendCooldown(resendCooldown - 1), 1000);
    return () => window.clearTimeout(timeout);
  }, [resendCooldown]);

  function verifyCode(code: string) {
    resend.reset();
    setHasResent(false);
    verification.verify(code, {
      onSuccess: onAuthResult,
      onError: () => setInputKey(key => key + 1),
    });
  }

  function sendNewCode() {
    verification.reset();
    setHasResent(false);
    resend.authenticate(credentials, {
      onSuccess: result => {
        if (result.status !== 'email-verification-required') {
          onAuthResult(result);
          return;
        }

        setHasResent(true);
        setResendCooldown(RESEND_COOLDOWN_SECONDS);
        setInputKey(key => key + 1);
      },
    });
  }

  return (
    <Stack gap="lg">
      {verification.errorMessage && (
        <Alert.Container>
          <Alert role="alert" variant="danger" showIcon={false}>
            {verification.errorMessage}
          </Alert>
        </Alert.Container>
      )}
      {resend.errorMessage && (
        <Alert.Container>
          <Alert role="alert" variant="danger" showIcon={false}>
            {resend.errorMessage} {t('If you already have a code, you can still use it.')}
          </Alert>
        </Alert.Container>
      )}

      <Stack gap="md" align="center">
        <Text as="p" align="center">
          {tct('Enter the code we sent to [email]', {
            email: (
              <Text as="span" bold>
                {maskedEmail}
              </Text>
            ),
          })}
        </Text>
        {/* Eight boxes are wider than the page on small phones, so let them shrink */}
        <Container maxWidth="100%">
          <OTPInput
            key={inputKey}
            aria-label={t('Code from your email')}
            autoFocus
            disabled={isProcessing}
            format="00000000"
            onComplete={verifyCode}
          />
        </Container>
        {hasResent && (
          <Text as="p" role="status" align="center" size="sm">
            {t('We sent a new code. Earlier codes no longer work.')}
          </Text>
        )}
        <Text as="p" align="center" size="sm" variant="muted">
          {t(
            'Codes work for 15 minutes. If you don’t see the email, check your spam folder. If you have more than one, use the newest.'
          )}
        </Text>
        <Text as="p" align="center" size="sm" variant="muted">
          {t('We ask once in each browser, and again after your password changes.')}
        </Text>
      </Stack>

      <Flex justify="between">
        <Button
          size="xs"
          variant="transparent"
          icon={<IconArrow direction="left" />}
          disabled={isProcessing}
          onClick={onBack}
        >
          {t('Back to Login')}
        </Button>
        <Button
          size="xs"
          variant="transparent"
          busy={resend.isPending}
          disabled={isProcessing || resendCooldown > 0}
          onClick={sendNewCode}
        >
          {resendCooldown > 0
            ? t('Send a new code (%s)', resendCooldown)
            : t('Send a new code')}
        </Button>
      </Flex>

      <Text as="p" align="center" size="sm" variant="muted">
        {tct('Having trouble logging in? [support:Contact support].', {
          support: <ExternalLink href="https://www.sentry.help/" />,
        })}
      </Text>
    </Stack>
  );
}
