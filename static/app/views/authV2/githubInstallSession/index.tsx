import {useState} from 'react';
import {useParams} from 'react-router';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {getCsrfToken} from 'sentry/utils/getCsrfToken';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useUser} from 'sentry/utils/useUser';
import {AccountBadge} from 'sentry/views/authV2/components/accountBadge';
import {canRetryOAuthRequest} from 'sentry/views/authV2/oauth/errors';
import {OAuthLayout} from 'sentry/views/authV2/oauth/oauthLayout';
import {useAuthPageLoading} from 'sentry/views/authV2/useAuthPageLoading';

import {ConfirmStep} from './confirmStep';
import {ConnectionSummary} from './connectionSummary';
import {DecisionForm} from './decisionForm';
import {getResultTitle, ResultStep} from './resultStep';
import type {InstallSessionPage} from './types';
import {useInstallSessionPage} from './useInstallSessionPage';

function getTitle(page: Exclude<InstallSessionPage, {stage: 'redirect'}>): string {
  switch (page.stage) {
    case 'result':
      return getResultTitle(page);
    case 'linking':
      return t('Connecting GitHub…');
    case 'github':
      return t('Finish on GitHub');
    case 'elsewhere':
      return t('Already in Progress');
    default:
      return t('Connect GitHub');
  }
}

export default function GithubInstallSession() {
  const {sessionId = ''} = useParams<{sessionId: string}>();
  const user = useUser();
  // Signing in with another account changes the token. Keeping the first one means that
  // only the account shown here can submit a decision.
  const [csrfToken] = useState(getCsrfToken);
  const {error, isLoading, page, retry, switchAccount} = useInstallSessionPage(sessionId);
  const isSwitchingAccount = switchAccount.isPending;
  useAuthPageLoading(isLoading);

  if (isLoading) {
    return null;
  }

  const accountBadge = user?.id ? (
    <Stack gap="sm">
      <Text as="p" size="sm" variant="muted">
        {t('Signed in to Sentry as')}
      </Text>
      <AccountBadge
        user={user}
        isSwitchingAccount={isSwitchingAccount}
        onSwitchAccount={() => switchAccount.mutate()}
      />
      {switchAccount.error && (
        <Alert variant="danger">{getRequestErrorUserMessage(switchAccount.error)}</Alert>
      )}
    </Stack>
  ) : null;

  // Losing the connection while polling keeps the last page, but an answer replaces it.
  if (error && (!page || !canRetryOAuthRequest(error))) {
    return (
      <OAuthLayout title={t('Connect GitHub')}>
        <Alert variant="danger">{getRequestErrorUserMessage(error)}</Alert>
        {canRetryOAuthRequest(error) && <Button onClick={retry}>{t('Try again')}</Button>}
        {error instanceof RequestError && error.status === 403 && accountBadge}
      </OAuthLayout>
    );
  }

  if (!page) {
    return null;
  }

  return (
    <OAuthLayout title={getTitle(page)}>
      {page.stage === 'confirm' && (
        <Stack gap="xl">
          <ConfirmStep page={page} />
          {accountBadge}
          <DecisionForm
            csrfToken={csrfToken}
            sessionId={sessionId}
            disabled={isSwitchingAccount}
          />
        </Stack>
      )}
      {page.stage === 'github' && (
        <Stack gap="xl">
          <Text as="p" align="center">
            {t(
              'Sign in and finish the setup on GitHub. If you left GitHub, you can go back to it from here.'
            )}
          </Text>
          <ConnectionSummary {...page} />
          <DecisionForm csrfToken={csrfToken} sessionId={sessionId} disabled={false} />
        </Stack>
      )}
      {(page.stage === 'linking' || page.stage === 'result') && (
        // One element for both, so that screen readers announce the result.
        <Container role="status">
          {page.stage === 'result' ? (
            <ResultStep page={page} />
          ) : (
            <Text as="p" align="center">
              {t('This takes a few seconds.')}
            </Text>
          )}
        </Container>
      )}
      {page.stage === 'elsewhere' && (
        <Text as="p" align="center">
          {t(
            'This request was approved by someone else or in another browser, and has to be finished there. Start again if you want to do it here.'
          )}
        </Text>
      )}
    </OAuthLayout>
  );
}
