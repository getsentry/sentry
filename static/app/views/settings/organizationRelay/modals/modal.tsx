import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

type Props = {
  content: React.ReactElement;
  disabled: boolean;
  onSave: () => void;
  title: string;
  btnSaveLabel?: string;
} & ModalRenderProps;

export function Modal({
  title,
  onSave,
  content,
  disabled,
  Header,
  Body,
  Footer,
  closeModal,
  btnSaveLabel = t('Save'),
}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{title}</Heading>
      </Header>
      <Body>{content}</Body>
      <Footer>
        <Button onClick={closeModal}>{t('Cancel')}</Button>
        <Button
          onClick={event => {
            event.preventDefault();
            onSave();
          }}
          disabled={disabled}
          type="submit"
          variant="primary"
          form="relay-form"
        >
          {btnSaveLabel}
        </Button>
      </Footer>
    </Fragment>
  );
}
