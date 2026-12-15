import {Fragment} from 'react';

import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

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
        <OrganizationAvatarChooser organization={organization} />
      </Body>
    </Fragment>
  );
}

export function openOrganizationAvatarModal() {
  openModal(modalProps => <OrganizationAvatarModal {...modalProps} />);
}
