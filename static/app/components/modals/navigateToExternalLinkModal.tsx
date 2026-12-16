import {Fragment} from 'react';
import styled from '@emotion/styled';

import {Button, LinkButton} from '@sentry/scraps/button';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {isValidUrl} from 'sentry/utils/string/isValidUrl';

type Props = ModalRenderProps & {linkText: string};

export function NavigateToExternalLinkModal({Body, closeModal, Header, linkText}: Props) {
  const handleClose = () => closeModal();

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Heads up')}</Heading>
      </Header>
      <Body>
        <p data-test-id="external-link-warning">
          {t(
            "You're leaving Sentry and will be redirected to the following external website:"
          )}
        </p>
        <ParagraphContainer>{linkText}</ParagraphContainer>
        &nbsp;
      </Body>
      <ButtonContainer>
        <ButtonBar>
          {isValidUrl(linkText) && (
            <LinkButton variant="primary" href={linkText} onClick={handleClose} external>
              {t('Continue')}
            </LinkButton>
          )}
          <Button variant="secondary" onClick={handleClose}>
            {t('Cancel')}
          </Button>
        </ButtonBar>
      </ButtonContainer>
    </Fragment>
  );
}

const ButtonContainer = styled('div')`
  display: flex;
  flex-direction: column;
  gap: 10px;
`;

const ParagraphContainer = styled('p')`
  word-break: break-all;
  white-space: normal;
`;

const ButtonBar = styled('div')`
  display: flex;
  flex-direction: row;
  gap: 5px;
  justify-content: end;
`;
