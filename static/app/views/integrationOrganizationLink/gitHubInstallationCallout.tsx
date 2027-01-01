import {Alert} from '@sentry/scraps/alert';

import {t} from 'sentry/locale';

/**
 * Shown on the org-link page when the user arrives from a GitHub-initiated
 * install (the Sentry app was installed from GitHub's side rather than from the
 * Sentry integrations directory). The next step signs the user in to GitHub,
 * and the installation pipeline confirms that GitHub account manages the
 * installation before connecting it.
 */
export function GitHubInstallationCallout() {
  return (
    <Alert.Container>
      <Alert variant="info">
        {t(
          'Choose the Sentry organization to connect this GitHub installation to. You will then sign in to GitHub so Sentry can confirm your GitHub account manages this installation.'
        )}
      </Alert>
    </Alert.Container>
  );
}
