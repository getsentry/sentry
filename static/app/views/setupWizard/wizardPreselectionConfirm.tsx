import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

/**
 * Shown when an organization and project are preselected via the URL. The
 * wizard hands a long-lived auth token to whoever is driving the terminal
 * session, so minting it requires a deliberate action from the signed-in
 * user rather than happening on page load.
 */
export function WizardPreselectionConfirm({
  organizationSlug,
  projectSlug,
  onConfirm,
}: {
  onConfirm: () => void;
  organizationSlug: string;
  projectSlug: string;
}) {
  return (
    <Stack gap="xl">
      <Heading as="h5" size="xl">
        {t('Connect to the setup wizard')}
      </Heading>
      <Text>
        {tct(
          'A setup wizard running in your terminal is asking to connect to the [project] project in [organization]. Continuing creates an authentication token and sends it to the wizard. Only continue if you started this wizard yourself.',
          {
            project: (
              <Text as="span" bold>
                {projectSlug}
              </Text>
            ),
            organization: (
              <Text as="span" bold>
                {organizationSlug}
              </Text>
            ),
          }
        )}
      </Text>
      <Flex justify="end" borderTopColor="secondary" paddingTop="xl">
        <Button variant="primary" onClick={onConfirm}>
          {t('Connect')}
        </Button>
      </Flex>
    </Stack>
  );
}
