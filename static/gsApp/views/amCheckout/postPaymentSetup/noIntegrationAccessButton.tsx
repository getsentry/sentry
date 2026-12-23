import {Button} from '@sentry/scraps/button';

import {t} from 'sentry/locale';

interface NoIntegrationAccessButtonProps {
  children: string;
}

export function NoIntegrationAccessButton({children}: NoIntegrationAccessButtonProps) {
  return (
    <Button
      disabled
      tooltipProps={{
        title: t('You must be an organization owner, manager or admin to connect this.'),
      }}
    >
      {children}
    </Button>
  );
}
