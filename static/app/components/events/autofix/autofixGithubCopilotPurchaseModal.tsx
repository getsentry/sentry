import {Fragment} from 'react';

import {Button, LinkButton} from '@sentry/scraps/button';
import {ExternalLink} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

const GITHUB_COPILOT_URL = 'https://github.com/features/copilot';

export function AutofixGithubCopilotPurchaseModal({
  Header,
  Title,
  Body,
  Footer,
  closeModal,
}: ModalRenderProps) {
  return (
    <Fragment>
      <Header closeButton>
        <Title>{t('GitHub Copilot License Required')}</Title>
      </Header>
      <Body>
        <Text as="p">
          {tct(
            'Your GitHub account does not have an active GitHub Copilot license. To use Copilot as a coding agent, you will need an active [link:Copilot subscription].',
            {link: <ExternalLink href={GITHUB_COPILOT_URL} />}
          )}
        </Text>
      </Body>
      <Footer>
        <Button onClick={closeModal}>{t('Remind me later')}</Button>
        <LinkButton href={GITHUB_COPILOT_URL} external variant="primary">
          {t('Get GitHub Copilot')}
        </LinkButton>
      </Footer>
    </Fragment>
  );
}
