import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface SignInAgainAlertProps {
  onSignIn: () => void;
  busy?: boolean;
}

export function SignInAgainAlert({onSignIn, busy}: SignInAgainAlertProps) {
  return (
    <Alert
      variant="warning"
      trailingItems={
        <Button size="xs" busy={busy} onClick={onSignIn}>
          {t('Sign In Again')}
        </Button>
      }
    >
      {t("Sign in again to continue. We'll keep your changes.")}
    </Alert>
  );
}
