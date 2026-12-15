import {Fragment} from 'react';

import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

import {OrganizationAvatarChooser} from 'sentry/components/avatarChooser/organizationAvatarChooser';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

function OrganizationAvatarModal({Body, Header}: ModalRenderProps) {
  const organization = useOrganization();

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Organization avatar')}</Heading>
      </Header>
      <Body>
        {/* Says the logo is optional here, not in the shared chooser, so org
            settings keeps its own wording. */}
        <Stack gap="xl">
          <Text as="p" variant="muted">
            {t(
              'Your logo shows across Sentry for everyone in %s. Adding one is optional: the initials work fine until you do.',
              organization.name
            )}
          </Text>
          <OrganizationAvatarChooser organization={organization} />
        </Stack>
      </Body>
    </Fragment>
  );
}

export function openOrganizationAvatarModal() {
  openModal(modalProps => <OrganizationAvatarModal {...modalProps} />);
}
