import {IconEdit} from '@sentry/icons/edit';

import {OrganizationAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {openOrganizationAvatarModal} from './organizationAvatarModal';

/**
 * Whose setup this is: the organization's logo, then its name. For members who
 * can change the logo, all of it opens the logo modal.
 */
export function OrganizationMark() {
  const organization = useOrganization();
  const mark = (
    <Flex align="center" gap="md" minWidth="0">
      <OrganizationAvatar aria-hidden organization={organization} size={20} />
      {/* Regular weight even inside the button, which would make it bold. */}
      <Text size="lg" variant="muted" bold={false} ellipsis>
        {organization.name}
      </Text>
    </Flex>
  );

  if (!organization.access.includes('org:write')) {
    return mark;
  }

  // The hint is part of the button's name, so screen readers hear what the
  // click does, and touch screens, which cannot hover, always show it.
  return (
    // Hugs the button, so the hint shows only where a click opens the modal.
    <RevealOnHover minWidth="0">
      <Button variant="transparent" size="zero" onClick={openOrganizationAvatarModal}>
        <Flex align="center" gap="md" minWidth="0">
          {mark}
          <RevealOnHover.Action>
            <Flex align="center" gap="xs">
              <IconEdit aria-hidden size="xs" variant="muted" />
              <Text size="sm" variant="muted">
                {t('Change logo')}
              </Text>
            </Flex>
          </RevealOnHover.Action>
        </Flex>
      </Button>
    </RevealOnHover>
  );
}
