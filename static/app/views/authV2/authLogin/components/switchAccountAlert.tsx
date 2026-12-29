import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {logout} from 'sentry/actionCreators/account';
import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useApi} from 'sentry/utils/useApi';

interface SwitchAccountAlertProps {
  /**
   * Where to go after signing out, so the same login page loads again.
   */
  redirectUrl: string;
  warnings: string[];
}

/**
 * Tells a signed-in user why they're on an organization's login page. Signing out
 * brings back the social login buttons, which the API only returns without a session.
 */
export function SwitchAccountAlert({redirectUrl, warnings}: SwitchAccountAlertProps) {
  const api = useApi({persistInFlight: true});
  const switchAccount = useMutation({mutationFn: () => logout(api, {redirectUrl})});

  return (
    <Stack gap="md">
      <Alert variant="warning">
        <Stack align="start" gap="md">
          {warnings.map(warning => (
            <Text key={warning}>{warning}</Text>
          ))}
          <Button
            size="xs"
            busy={switchAccount.isPending || switchAccount.isSuccess}
            onClick={() => switchAccount.mutate()}
          >
            {t('Switch account')}
          </Button>
        </Stack>
      </Alert>
      {switchAccount.isError && (
        <Alert variant="danger">
          {getRequestErrorUserMessage(
            switchAccount.error,
            t('Unable to sign you out. Try again.')
          )}
        </Alert>
      )}
    </Stack>
  );
}
