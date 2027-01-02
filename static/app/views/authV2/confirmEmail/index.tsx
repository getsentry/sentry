import {Fragment, useState} from 'react';
import {useTheme} from '@emotion/react';
import {useMutation, useQuery} from '@tanstack/react-query';
import {AnimatePresence, motion} from 'motion/react';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useParams} from 'sentry/utils/useParams';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

interface ConfirmEmailToken {
  email: string | null;
  valid: boolean;
}

const EMAIL_SETTINGS_URL = '/settings/account/emails/';

export default function ConfirmEmail() {
  const theme = useTheme();
  const {userId, token} = useParams<{token: string; userId: string}>();
  const [isTokenInvalid, setTokenInvalid] = useState(false);

  const lookup = useQuery({
    ...apiOptions.as<ConfirmEmailToken>()('/auth/confirm-email/', {
      query: {userId, token},
      staleTime: 0,
    }),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const confirm = useMutation({
    mutationFn: () =>
      fetchMutation<void>({
        url: getApiUrl('/auth/confirm-email/'),
        method: 'POST',
        data: {userId, token},
      }),
    onError: error => {
      if (error instanceof RequestError && error.status === 400) {
        setTokenInvalid(true);
      }
    },
  });
  useAuthPageLoading(lookup.isPending);

  if (lookup.isPending) {
    return null;
  }

  const email = lookup.data?.email;
  const step = confirm.isSuccess
    ? 'confirmed'
    : isTokenInvalid || lookup.data?.valid === false
      ? 'invalid'
      : lookup.isError
        ? 'error'
        : 'confirm';

  return (
    <Stack width="100%" maxWidth="360px" gap="2xl">
      <SentryDocumentTitle title={t('Confirm Email')} />
      <Heading as="h1" size="3xl" align="center">
        {t('Confirm Email')}
      </Heading>
      <AnimatePresence initial={false} mode="wait">
        <MotionContent
          key={step}
          width="100%"
          gap="lg"
          initial={{opacity: 0, y: 8}}
          animate={{opacity: 1, y: 0}}
          exit={{opacity: 0, y: -8}}
          transition={theme.motion.framer.smooth.moderate}
        >
          {step === 'confirmed' && (
            <Fragment>
              <Text align="center">
                {tct('[email] is now verified.', {email: <strong>{email}</strong>})}
              </Text>
              <LinkButton variant="primary" to={EMAIL_SETTINGS_URL}>
                {t('Go to email settings')}
              </LinkButton>
            </Fragment>
          )}
          {step === 'invalid' && (
            <Fragment>
              <Alert variant="warning">
                {t(
                  'This confirmation link is invalid or expired. Send a new one from your email settings.'
                )}
              </Alert>
              <LinkButton to={EMAIL_SETTINGS_URL}>{t('Go to email settings')}</LinkButton>
            </Fragment>
          )}
          {step === 'error' && (
            <Fragment>
              <Alert variant="danger">
                {getRequestErrorUserMessage(
                  lookup.error,
                  t('Unable to check this confirmation link. Try again.')
                )}
              </Alert>
              <Button
                busy={lookup.isFetching}
                disabled={lookup.isFetching}
                onClick={() => lookup.refetch()}
              >
                {t('Try again')}
              </Button>
            </Fragment>
          )}
          {step === 'confirm' && (
            <Fragment>
              <Text align="center" variant="muted">
                {t('Confirm that you want to use this email address with Sentry.')}
              </Text>
              <Stack borderColor="secondary" radius="md" padding="lg" align="center">
                <Text bold>{email}</Text>
              </Stack>
              {confirm.isError && (
                <Alert variant="danger">
                  {getRequestErrorUserMessage(
                    confirm.error,
                    t('Unable to confirm your email. Try again.')
                  )}
                </Alert>
              )}
              <Button
                variant="primary"
                busy={confirm.isPending}
                onClick={() => confirm.mutate()}
              >
                {t('Confirm email')}
              </Button>
            </Fragment>
          )}
        </MotionContent>
      </AnimatePresence>
    </Stack>
  );
}

const MotionContent = motion.create(Stack);
