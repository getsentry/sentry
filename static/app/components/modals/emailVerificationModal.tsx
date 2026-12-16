import {Fragment} from 'react';

import {Link} from '@sentry/scraps/link';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {EmailAddresses} from 'sentry/views/settings/account/accountEmails';
import {TextBlock} from 'sentry/views/settings/components/text/textBlock';

type Props = Pick<ModalRenderProps, 'Body' | 'Header'> & {actionMessage?: string};

export function EmailVerificationModal({
  Header,
  Body,
  actionMessage = 'taking this action',
}: Props) {
  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Action Required')}</Heading>
      </Header>
      <Body>
        <TextBlock>
          {tct(
            'Please verify your primary email address before [actionMessage], or [link].',
            {
              actionMessage,
              link: (
                <Link to="/settings/account/emails/" data-test-id="email-settings-link">
                  {t('go to your email settings')}
                </Link>
              ),
            }
          )}
        </TextBlock>
        <EmailAddresses />
      </Body>
    </Fragment>
  );
}
