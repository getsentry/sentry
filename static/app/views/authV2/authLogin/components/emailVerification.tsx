import {useEffect} from 'react';
import {IconArrow} from '@sentry/icons/arrow';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {OTPInput} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {
  type EmailAuthResult,
  useEmailVerification,
} from 'sentry/views/authV2/authLogin/hooks/useEmailAuth';

interface EmailVerificationProps {
  codesSent: number;
  isResending: boolean;
  onAuthResult: (result: EmailAuthResult) => void;
  onBack: () => void;
  onResend: () => void;
  resendError: string | null;
}

export function EmailVerification({
  codesSent,
  isResending,
  onAuthResult,
  onBack,
  onResend,
  resendError,
}: EmailVerificationProps) {
  const verification = useEmailVerification();
  const isVerifying = verification.isPending || Boolean(verification.result);
  const isProcessing = isVerifying || isResending;
  const errorMessage = verification.errorMessage ?? resendError;

  useEffect(() => {
    if (verification.result) {
      onAuthResult(verification.result);
    }
  }, [verification.result, onAuthResult]);

  return (
    <Stack gap="lg">
      {errorMessage && (
        <Alert.Container>
          <Alert role="alert" variant="danger" showIcon={false}>
            {errorMessage}
          </Alert>
        </Alert.Container>
      )}

      <Stack gap="md" align="center">
        <Text as="p" align="center">
          {t('Enter the code we sent to your account’s primary email address')}
        </Text>
        <OTPInput
          // Start empty after a rejected code or a new one
          key={`${codesSent}-${errorMessage}`}
          disabled={isProcessing}
          format="00000000"
          onComplete={verification.verify}
        />
        <Text as="p" align="center" size="sm" variant="muted">
          {t(
            'We ask for this the first time you sign in with your password in a browser.'
          )}
        </Text>
        {codesSent > 1 && !isProcessing && !errorMessage && (
          <Text as="p" role="status" align="center" size="sm">
            {t('We sent a new code. Earlier codes no longer work.')}
          </Text>
        )}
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
          busy={isResending}
          disabled={isProcessing}
          onClick={() => {
            verification.reset();
            onResend();
          }}
        >
          {t('Send a new code')}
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
