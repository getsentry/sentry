import {LinkButton} from '@sentry/scraps/button';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Leaves setup for the issues page.
 */
export function ExitSetupButton() {
  const organization = useOrganization();
  return (
    <LinkButton variant="transparent" to={`/organizations/${organization.slug}/issues/`}>
      {t('Exit setup')}
    </LinkButton>
  );
}
