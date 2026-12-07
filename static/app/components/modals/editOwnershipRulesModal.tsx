import {Fragment} from 'react';
import {css, type Theme} from '@emotion/react';

import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

import type {EditOwnershipRulesModalOptions} from 'sentry/actionCreators/modal';
import {t} from 'sentry/locale';
import {EditOwnershipRules} from 'sentry/views/settings/project/projectOwnership/editRulesModal';

type Props = ModalRenderProps & EditOwnershipRulesModalOptions;

function EditOwnershipRulesModal({Body, Header, onSave, closeModal, ...props}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4" size="xl">
          {t('Edit Ownership Rules')}
        </Heading>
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

export default EditOwnershipRulesModal;
