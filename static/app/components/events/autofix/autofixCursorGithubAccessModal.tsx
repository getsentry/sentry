import {Fragment} from 'react';

import {Button, LinkButton} from '@sentry/scraps/button';
import {ExternalLink} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

const CURSOR_GITHUB_APP_URL = 'https://github.com/apps/cursor';

export function AutofixCursorGithubAccessModal({
  Header,
  Body,
  Footer,
  closeModal,
}: ModalRenderProps) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Grant Cursor GitHub Access')}</Heading>
      </Header>
      <Body>
        <Text as="p">
          {tct(
            'Cursor does not have access to this repository. To use Cursor as a coding agent, you need to install the [link:Cursor GitHub App] and grant it access to your repository.',
            {link: <ExternalLink href={CURSOR_GITHUB_APP_URL} />}
          )}
        </Text>
      </Body>
      <Footer>
        <Button onClick={closeModal}>{t('Remind me later')}</Button>
        <LinkButton href={CURSOR_GITHUB_APP_URL} external variant="primary">
          {t('Install Cursor GitHub App')}
        </LinkButton>
      </Footer>
    </Fragment>
  );
}
