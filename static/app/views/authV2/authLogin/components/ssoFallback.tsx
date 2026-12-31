import {Fragment} from 'react';
import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import type {
  EmailAuthResult,
  EmailCodeSent,
} from 'sentry/views/authV2/authLogin/hooks/useEmailAuth';

interface SsoFallbackProps {
  onResult: (result: EmailAuthResult | EmailCodeSent) => void;
  requestFallback: () => Promise<EmailAuthResult | EmailCodeSent>;
}

/**
 * Lets an owner continue without SSO, such as when the identity provider is broken.
 */
export function SsoFallback({onResult, requestFallback}: SsoFallbackProps) {
  const fallback = useMutation({mutationFn: requestFallback, onSuccess: onResult});
  // Another owner linked SSO after the page loaded, so trying again can't work.
  const isRefused =
    fallback.error instanceof RequestError && fallback.error.status === 403;

  return (
    <Stack gap="md" align="center">
      {fallback.error && (
        <Container width="100%">
          <Alert role="alert" variant="danger" showIcon={false}>
            {getRequestErrorUserMessage(
              fallback.error,
              t('Couldn’t continue without SSO. Try again.')
            )}
          </Alert>
        </Container>
      )}
      {!isRefused && (
        <Fragment>
          <Button
            analyticsEventKey="auth.login.sso_fallback_clicked"
            analyticsEventName="Auth: Login SSO Fallback Clicked"
            busy={fallback.isPending || fallback.isSuccess}
            size="sm"
            onClick={() => fallback.mutate()}
          >
            {t('Continue without SSO')}
          </Button>
          <Text as="p" align="center" size="sm" variant="muted">
            {t(
              'No owner has linked SSO yet, so you can continue without it. We’ll verify it’s you and email every owner.'
            )}
          </Text>
        </Fragment>
      )}
    </Stack>
  );
}
