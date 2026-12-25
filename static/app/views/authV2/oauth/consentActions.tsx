import {Button} from '@sentry/scraps/button';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {ConsentFooter} from './consentNotice';
import type {OAuthApplication} from './types';
import {useClickThroughDelay} from './useClickThroughDelay';

interface ConsentActionsProps {
  application: OAuthApplication;
  busy: boolean;
  canApprove: boolean;
  disabled: boolean;
  onDeny: () => void;
  /** Settings page of the service account being authorized, when there is one. */
  serviceAccountUrl?: string;
}

export function ConsentActions({
  application,
  busy,
  canApprove,
  disabled,
  onDeny,
  serviceAccountUrl,
}: ConsentActionsProps) {
  const {canInteract, remainingSeconds} = useClickThroughDelay();

  return (
    <Stack gap="lg">
      <Grid columns="3fr 1fr" gap="md" paddingTop="xl">
        <Button
          type="submit"
          aria-label={t('Authorize')}
          variant="primary"
          busy={busy}
          disabled={disabled || !canApprove || !canInteract}
        >
          <Text tabular variant="inherit">
            {remainingSeconds
              ? t('Authorize (wait %ss)', remainingSeconds)
              : t('Authorize')}
          </Text>
        </Button>
        <Button disabled={disabled} onClick={onDeny}>
          {t('Deny')}
        </Button>
      </Grid>
      <ConsentFooter application={application} serviceAccountUrl={serviceAccountUrl} />
    </Stack>
  );
}
