import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {SsoRequirement} from 'sentry/utils/requestError/getSsoRequirement';

interface ConsentErrorProps {
  canRetry: boolean;
  message: string;
  onRetry: () => void;
  sso: SsoRequirement | undefined;
}

export function ConsentError({canRetry, message, onRetry, sso}: ConsentErrorProps) {
  return (
    <Stack gap="md">
      <Alert variant="danger">
        {sso
          ? t(
              '%s requires single sign-on. Sign in with SSO to continue.',
              sso.organizationSlug
            )
          : message}
      </Alert>
      {sso && (
        <LinkButton variant="primary" href={sso.loginUrl}>
          {t('Sign in with SSO')}
        </LinkButton>
      )}
      {canRetry && <Button onClick={onRetry}>{t('Start over')}</Button>}
    </Stack>
  );
}
