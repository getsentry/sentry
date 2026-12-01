import {IconWarning} from '@sentry/icons/warning';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {Team} from 'sentry/types/organization';

interface TeamAdminProjectCreationNoticeProps {
  /**
   * The teams the member administers, where they can still create projects.
   */
  teams: Team[];
  /**
   * Shows a "Set up manually" button that switches to the manual form.
   */
  onSetupInBrowser?: () => void;
}

export function TeamAdminProjectCreationNotice({
  teams,
  onSetupInBrowser,
}: TeamAdminProjectCreationNoticeProps) {
  return (
    <Flex gap="sm" align="start">
      <Flex paddingTop="2xs" flexShrink={0}>
        <IconWarning size="sm" variant="warning" />
      </Flex>
      <Stack gap="xs" align="start">
        <Text size="sm" variant="secondary" density="comfortable">
          {t(
            'Your organization only lets members create projects on teams they administer: %s. Tell your agent to use one of these teams, or ask an owner or manager to create the project for you.',
            teams.map(team => `#${team.slug}`).join(', ')
          )}
        </Text>
        {onSetupInBrowser ? (
          <Button variant="link" size="xs" onClick={onSetupInBrowser}>
            {t('Set up manually')}
          </Button>
        ) : null}
      </Stack>
    </Flex>
  );
}
