import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {tct} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Shown next to repository pickers. A repo is often missing because the SCM
 * installation was granted access to only some repositories, so point the user
 * at the page that lists what each installation can see. Opens in a new tab so
 * the picker's state (modal, onboarding step) is kept.
 */
export function RepoAccessHint() {
  const organization = useOrganization();

  return (
    <Text size="sm" variant="muted">
      {tct(
        "Don't see the repository you want? Check that Sentry has access to it. [link:Go to repositories]",
        {
          link: (
            <ExternalLink href={normalizeUrl(`/settings/${organization.slug}/repos/`)} />
          ),
        }
      )}
    </Text>
  );
}
