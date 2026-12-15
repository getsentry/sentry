import {Fragment} from 'react';
import {css, type Theme} from '@emotion/react';

import type {ModalRenderProps} from '@sentry/scraps/modal';

import type {EditOwnershipRulesModalOptions} from 'sentry/actionCreators/modal';
import {t} from 'sentry/locale';
import {EditOwnershipRules} from 'sentry/views/settings/project/projectOwnership/editRulesModal';

type Props = ModalRenderProps & EditOwnershipRulesModalOptions;

export function EditOwnershipRulesModal({
  Body,
  Header,
  Title,
  onSave,
  closeModal,
  ...props
}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Title>{t('Edit Ownership Rules')}</Title>
      </Header>
      <Body>
        <EditOwnershipRules {...props} onSave={onSave} onCancel={closeModal} />
      </Body>
    </Fragment>
  );
}

export const modalCss = (theme: Theme) => css`
  @media (min-width: ${theme.breakpoints.sm}) {
    width: 80%;
  }
  [role='document'] {
    overflow: initial;
  }
`;
