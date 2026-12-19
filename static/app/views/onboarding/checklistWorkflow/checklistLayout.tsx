import type {ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';

import brokenCodeImage from 'sentry-images/spot/broken-code-dark-textured.png';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {useChecklistStep} from './checklistContext';
import {appear, MotionContainer} from './checklistMotion';
import {ChecklistProgress, ChecklistSidebar} from './checklistSidebar';
import {ExitSetupButton} from './exitSetupButton';
import {OrganizationMark} from './organizationMark';

/**
 * The page: the setup overview on the left, in 40% of the width, and the
 * current step on the right. Below 1024px there is no overview: a short
 * progress bar above the step stands in for it.
 */
export function ChecklistLayout({children}: {children: ReactNode}) {
  return (
    // Responsive props are container queries, and nothing above this page is a
    // container, so the page measures itself.
    <Container containerType="inline-size">
      {/* On wide screens the step scrolls in its own box and the window does
          not scroll. Modals lock scrolling with overflow: hidden on <html>,
          which turns <body> into a scroll box that never scrolls, so a sticky
          sidebar would move up by the page's scroll distance. */}
      <PageGrid
        columns={{xs: '1fr', '3xl': 'minmax(0, 360px) minmax(0, 1fr)'}}
        rows={{xs: 'auto', '3xl': 'minmax(0, 1fr)'}}
        minHeight="100vh"
        height={{xs: 'auto', '3xl': '100vh'}}
        padding={{xs: 'md', sm: 'lg', '3xl': '0'}}
        background="primary"
        position="relative"
      >
        {/* Decoration only, on wide screens, behind everything else. */}
        <IllustrationClip display={{xs: 'none', '3xl': 'block'}}>
          <Illustration src={brokenCodeImage} alt="" />
        </IllustrationClip>
        <ChecklistSidebar />
        {/* The step starts at the top, level with the organization in the
            sidebar, and the pane scrolls when the step is taller than it. */}
        <Stack
          as="main"
          gap={{xs: '2xl', '3xl': '3xl'}}
          padding={{xs: 'md', sm: 'xl', '3xl': '3xl'}}
          overflowY={{xs: 'visible', '3xl': 'auto'}}
        >
          <Stack gap="xl">
            <Flex justify="between" align="center" gap="md">
              {/* The sidebar shows the organization on wide screens. */}
              <Container display={{xs: 'block', '3xl': 'none'}} minWidth="0">
                <OrganizationMark />
              </Container>
              <Container flexShrink={0} marginLeft="auto">
                <ExitSetupButton />
              </Container>
            </Flex>
            {/* Narrow screens have no sidebar, so this bar stands in for its
                stages and picks. */}
            <Container display={{xs: 'block', '3xl': 'none'}}>
              <ChecklistProgress />
            </Container>
          </Stack>
          {/* As wide as a step's widest part. Each step keeps the rest to a
              narrower column. */}
          <Flex justify="center">
            <Stack width="100%" maxWidth={WIDE_WIDTH}>
              {children}
            </Stack>
          </Flex>
        </Stack>
      </PageGrid>
    </Container>
  );
}

interface ChecklistStepProps {
  children: ReactNode;
  title: string;
  /**
   * The way forward, at the end of the footer.
   */
  footerEnd?: ReactNode;
  /**
   * At the start of the footer.
   */
  footerStart?: ReactNode;
  /**
   * Below the step, wider than the step's column, for content that needs the
   * room. The footer stays in the column, under the title.
   */
  wide?: ReactNode;
}

const STEP_WIDTH = '480px';
const WIDE_WIDTH = '920px';

/**
 * Frames one step: its title, the step itself, and the ways back and forward.
 */
export function ChecklistStep({
  children,
  footerEnd,
  footerStart,
  title,
  wide,
}: ChecklistStepProps) {
  const {canGoBack, goBack} = useChecklistStep();
  const hasFooter = footerStart || footerEnd;

  return (
    // Fades in as the user moves from step to step.
    <MotionContainer {...appear}>
      <Stack as="section" aria-label={title} gap="2xl" align="center">
        <Stack width="100%" maxWidth={STEP_WIDTH} gap="2xl">
          <Stack gap="md" align="start">
            {canGoBack ? (
              <Button
                size="sm"
                variant="transparent"
                icon={<IconArrow direction="left" />}
                onClick={goBack}
              >
                {t('Back')}
              </Button>
            ) : null}
            <StepTitle as="h1" size="3xl" textWrap="balance">
              {title}
            </StepTitle>
          </Stack>
          <Stack gap="lg">{children}</Stack>
        </Stack>
        {wide ? <Container width="100%">{wide}</Container> : null}
        {hasFooter ? (
          // The step's own actions on the left and forward on the right, even
          // when one is missing.
          <Flex
            justify="between"
            align="center"
            gap="md"
            wrap="wrap"
            width="100%"
            maxWidth={STEP_WIDTH}
          >
            <Flex align="center" gap="md">
              {footerStart}
            </Flex>
            <Flex align="center" gap="xs">
              {footerEnd}
            </Flex>
          </Flex>
        ) : null}
      </Stack>
    </MotionContainer>
  );
}

// Its own layer, so the illustration below can sit behind all of the page.
const PageGrid = styled(Grid)`
  isolation: isolate;
`;

const StepTitle = styled(Heading)`
  color: ${p => p.theme.tokens.content.headings};
`;

// Fills the page and clips the illustration that hangs off its corner.
const IllustrationClip = styled(Container)`
  position: absolute;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
`;

const Illustration = styled('img')`
  position: absolute;
  right: -180px;
  bottom: -120px;
  width: 380px;
  transform: rotate(-37.98deg);
`;
