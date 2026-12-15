import type {ReactNode} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconSentry} from '@sentry/icons/sentry';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {useChecklistStep} from './checklistContext';
import {ChecklistSidebar} from './checklistSidebar';

/**
 * The page: the current step on the left, the setup overview on the right.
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
      <Grid
        columns={{xs: '1fr', md: 'minmax(0, 1fr) minmax(320px, 36%)'}}
        rows={{xs: 'auto', md: 'minmax(0, 1fr)'}}
        minHeight="100vh"
        height={{xs: 'auto', md: '100vh'}}
      >
        <Flex
          as="main"
          justify="center"
          align="start"
          background="primary"
          padding={{xs: 'xl', md: '3xl'}}
          overflowY={{xs: 'visible', md: 'auto'}}
        >
          <Stack width="100%" maxWidth="520px" paddingTop={{xs: '0', md: '3xl'}}>
            {children}
          </Stack>
        </Flex>
        <ChecklistSidebar />
      </Grid>
    </Container>
  );
}

interface ChecklistStepProps {
  children: ReactNode;
  title: string;
  description?: ReactNode;
  footerEnd?: ReactNode;
  footerStart?: ReactNode;
}

/**
 * Frames one step: where it sits in the setup, its title, the step itself and
 * the ways out of it.
 */
export function ChecklistStep({
  children,
  description,
  footerEnd,
  footerStart,
  title,
}: ChecklistStepProps) {
  const {stageNumber, stageCount, canGoBack, goBack} = useChecklistStep();

  return (
    <Stack as="section" aria-label={title} gap="2xl">
      <Stack gap="md">
        <Flex justify="between" align="center" gap="md">
          <Flex align="center" gap="sm">
            <IconSentry />
            <Text bold>{t('Setup Sentry')}</Text>
          </Flex>
          <Flex align="center" gap="lg">
            {canGoBack ? (
              // Zero size keeps the row as tall as the text, so the title does
              // not move when Back appears.
              <Button
                size="zero"
                variant="transparent"
                icon={<IconArrow direction="left" />}
                onClick={goBack}
              >
                {t('Back')}
              </Button>
            ) : null}
            <Text variant="muted">{t('Step %s of %s', stageNumber, stageCount)}</Text>
          </Flex>
        </Flex>
        <Heading as="h1" size="3xl">
          {title}
        </Heading>
        {description ? (
          <Text as="p" size="lg" variant="muted">
            {description}
          </Text>
        ) : null}
      </Stack>
      <Stack gap="lg">{children}</Stack>
      {footerStart || footerEnd ? (
        <Flex justify="between" align="center" gap="md" wrap="wrap">
          <Flex align="center" gap="xs">
            {footerStart}
          </Flex>
          <Flex align="center" gap="xs">
            {footerEnd}
          </Flex>
        </Flex>
      ) : null}
    </Stack>
  );
}
