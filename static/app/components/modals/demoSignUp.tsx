import {Fragment} from 'react';
import {css} from '@emotion/react';

import habitsSuccessfulCustomer from 'sentry-images/spot/habitsSuccessfulCustomer.jpg';

import {LinkButton} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Image} from '@sentry/scraps/image';
import {Container} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {extraQueryParameter, urlAttachQueryParams} from 'sentry/utils/demoMode';

type Props = ModalRenderProps;

export function DemoSignUpModal({Header, Body}: Props) {
  const signupUrl = urlAttachQueryParams(
    'https://sentry.io/signup/',
    extraQueryParameter()
  );
  const demoUrl = urlAttachQueryParams(
    'https://sentry.io/_/demo/',
    extraQueryParameter()
  );

  return (
    <Fragment>
      <Header title={t('Sign Up')} />
      <Body>
        <EmptyState
          title={
            <Text as="span" size="2xl">
              {t('Hey, like what you see?')}
            </Text>
          }
          description={
            <Text as="span" size="lg">
              {t(
                "Start your free trial, and create your first project to see what's broken in your code and how to fix it."
              )}
            </Text>
          }
          illustration={
            <Container maxWidth="280px">
              <Image src={habitsSuccessfulCustomer} alt="" radius="lg" />
            </Container>
          }
          action={
            <Fragment>
              <LinkButton
                variant="primary"
                href={signupUrl}
                onClick={() =>
                  trackAnalytics('growth.demo_modal_clicked_signup', {organization: null})
                }
              >
                {t('Start free trial')}
              </LinkButton>
              <LinkButton
                variant="secondary"
                href={demoUrl}
                onClick={() =>
                  trackAnalytics('growth.demo_modal_clicked_demo', {organization: null})
                }
              >
                {t('Request a demo')}
              </LinkButton>
            </Fragment>
          }
        />
      </Body>
    </Fragment>
  );
}

export const modalCss = css`
  width: 100%;
  max-width: 720px;
`;
