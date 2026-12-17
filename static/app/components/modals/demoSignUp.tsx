import {css} from '@emotion/react';

import habitsSuccessfulCustomer from 'sentry-images/spot/habitsSuccessfulCustomer.jpg';

import {LinkButton} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {HighlightCornerContainer} from 'sentry/components/highlightCornerModal';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {extraQueryParameter, urlAttachQueryParams} from 'sentry/utils/demoMode';

type Props = ModalRenderProps;

export function DemoSignUpModal({Header}: Props) {
  const signupUrl = urlAttachQueryParams(
    'https://sentry.io/signup/',
    extraQueryParameter()
  );
  const demoUrl = urlAttachQueryParams(
    'https://sentry.io/_/demo/',
    extraQueryParameter()
  );

  return (
    <HighlightCornerContainer>
      <Header title={t('Hey, like what you see?')} />
      <Flex gap="3xl" align="center">
        <Stack gap="3xl" paddingTop="2xl">
          <Text as="p" size="lg">
            {t(
              "Start your free trial, and create your first project to see what's broken in your code and how to fix it."
            )}
          </Text>
          <Grid flow="column" align="center" gap="md" maxWidth="250px">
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
          </Grid>
        </Stack>
        <Container maxWidth="360px" margin="auto">
          <Image src={habitsSuccessfulCustomer} alt="" radius="lg" />
        </Container>
      </Flex>
    </HighlightCornerContainer>
  );
}

export const modalCss = css`
  width: 100%;
  max-width: 1000px;
  [role='document'] {
    position: relative;
    overflow: visible;
  }
`;
