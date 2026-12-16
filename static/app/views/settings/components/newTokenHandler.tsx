import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {openModal} from '@sentry/scraps/modal';

import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t} from 'sentry/locale';

export function displayNewToken(token: string, onClose: () => void) {
  openModal(
    ({Title, Body, Footer, closeModal}) => (
      <Fragment>
        <Body>
          <VisuallyHidden>
            <Title>{t('New token')}</Title>
          </VisuallyHidden>
          <Alert.Container>
            <Alert variant="warning" showIcon={false}>
              {t("Please copy this token to a safe place — it won't be shown again!")}
            </Alert>
          </Alert.Container>
          <TextCopyInput aria-label={t('Generated token')}>{token}</TextCopyInput>
        </Body>
        <Footer>
          <Button onClick={closeModal} variant="primary">
            {t("I've saved it")}
          </Button>
        </Footer>
      </Fragment>
    ),
    {closeEvents: 'none', onClose}
  );
}
