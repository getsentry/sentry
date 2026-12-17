import {css} from '@emotion/react';
import styled from '@emotion/styled';

import habitsSuccessfulCustomer from 'sentry-images/spot/habitsSuccessfulCustomer.jpg';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Grid, type GridProps} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';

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
        <div>
          <TrialCheckInfo>
            <p>
              {t(
                "Start your free trial, and create your first project to see what's broken in your code and how to fix it."
              )}
            </p>
          </TrialCheckInfo>
          <StyledButtonBar>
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
          </StyledButtonBar>
        </div>
        <ImagePosition>
          <PositionRight src={habitsSuccessfulCustomer} />
        </ImagePosition>
      </Flex>
    </HighlightCornerContainer>
  );
}

const TrialCheckInfo = styled('div')`
  padding: ${p => p.theme.space['2xl']} 0;
  p {
    font-size: ${p => p.theme.font.size.lg};
    margin: 0;
  }
`;

export const modalCss = css`
  width: 100%;
  max-width: 1000px;
  [role='document'] {
    position: relative;
    overflow: visible;
  }
`;

const StyledButtonBar = styled((props: GridProps) => (
  <Grid flow="column" align="center" gap="md" {...props} />
))`
  margin-top: ${p => p.theme.space.xl};
  max-width: 250px;
`;

const ImagePosition = styled('div')`
  max-width: 360px;
  margin: auto;
`;

const PositionRight = styled('img')`
  border-radius: 0.5rem;
  pointer-events: none;
`;
