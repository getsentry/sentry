import {css, ThemeProvider} from '@emotion/react';
import styled from '@emotion/styled';

import {Flex, Container} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';
import {useInvertedTheme} from '@sentry/scraps/theme';

import {t} from 'sentry/locale';

import {TextTourAction, TourAction} from './components';

interface StartTourModalProps extends Pick<ModalRenderProps, 'closeModal' | 'Header'> {
  description: React.ReactNode;
  img: {alt: string; src: string};
  onDismissTour: () => void;
  onStartTour: () => void;
  /** Names the dialog and renders as the visible heading. */
  title: string;
  /** Small text shown above the title. */
  eyebrow?: string;
}

export function StartTourModal({
  closeModal,
  Header,
  onDismissTour,
  onStartTour,
  img,
  title,
  eyebrow,
  description,
}: StartTourModalProps) {
  const invertedTheme = useInvertedTheme();
  return (
    <ThemeProvider theme={invertedTheme}>
      <Header aria-label={title} />
      <Container
        radius="md"
        background="primary"
        overflow="hidden"
        // oxlint-disable-next-line react/todo
        css={theme => css`
          margin: -${theme.space['3xl']} -${theme.space['2xl']};

          @container (min-width: ${theme.container['3xl']}) {
            margin-inline: -${theme.space['3xl']};
          }
        `}
      >
        <ModalImage {...img} />
        <Container padding="lg xl">
          <TourTitle>
            {eyebrow && (
              <Text as="div" size="sm" bold>
                {eyebrow}
              </Text>
            )}
            {title}
          </TourTitle>
          <Description>{description}</Description>
          <Flex justify="end" marginTop="xl" gap="md">
            <TextTourAction
              onClick={() => {
                onDismissTour();
                closeModal();
              }}
            >
              {t('Maybe later')}
            </TextTourAction>
            <TourAction
              onClick={() => {
                onStartTour();
                closeModal();
              }}
              autoFocus
            >
              {t('Take a tour')}
            </TourAction>
          </Flex>
        </Container>
      </Container>
    </ThemeProvider>
  );
}

const ModalImage = styled('img')`
  width: calc(100% - ${p => p.theme.space.lg} - ${p => p.theme.space.lg});
  margin: ${p => p.theme.space.lg} 0 0 ${p => p.theme.space.lg};
  background-size: cover;
  background-position: center;
  border-radius: ${p => p.theme.radius.md};
  overflow: hidden;
`;

const TourTitle = styled('div')`
  color: ${p => p.theme.tokens.content.primary};
  font-size: ${p => p.theme.font.size.xl};
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const Description = styled('div')`
  font-size: ${p => p.theme.font.size.md};
  color: ${p => p.theme.tokens.content.primary};
  white-space: pre-line;
`;

export const startTourModalCss = css`
  width: 545px;
  [data-modal-content] {
    box-shadow: none;
    border: none;
  }
`;
