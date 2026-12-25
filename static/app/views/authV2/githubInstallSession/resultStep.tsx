import {Alert, type AlertProps} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

import {ConnectionSummary} from './connectionSummary';
import type {InstallSessionResult} from './types';

export function getResultTitle({isConnected, status}: InstallSessionResult): string {
  switch (status) {
    case 'completed':
      return t('GitHub Is Connected');
    case 'needs_owner_approval':
      return t('Waiting for a GitHub Owner');
    case 'denied':
      return t('Request Canceled');
    case 'expired':
      return t('This Request Expired');
    default:
      return isConnected ? t("GitHub Setup Didn't Finish") : t("GitHub Wasn't Connected");
  }
}

function getResultMessage({detail, status}: InstallSessionResult): string {
  if (detail) {
    return detail;
  }
  switch (status) {
    case 'completed':
      return t(
        'GitHub is connected. You can close this tab and go back to where you started.'
      );
    case 'expired':
      return t("GitHub wasn't connected. Start again to get a new link.");
    default:
      return t("GitHub wasn't connected.");
  }
}

const ALERT_VARIANTS: Record<InstallSessionResult['status'], AlertProps['variant']> = {
  completed: 'success',
  needs_owner_approval: 'info',
  denied: 'warning',
  expired: 'warning',
  failed: 'danger',
};

export function ResultStep({page}: {page: InstallSessionResult}) {
  return (
    <Stack gap="xl">
      <Alert variant={ALERT_VARIANTS[page.status]}>{getResultMessage(page)}</Alert>
      {page.githubLogin && (
        <Text as="p">
          {tct(
            "You signed in to GitHub as [login]. If that's the wrong account, switch accounts on GitHub and start again.",
            {login: <strong>{page.githubLogin}</strong>}
          )}
        </Text>
      )}
      <ConnectionSummary
        githubAccount={page.githubAccount}
        organization={page.organization}
      />
    </Stack>
  );
}
