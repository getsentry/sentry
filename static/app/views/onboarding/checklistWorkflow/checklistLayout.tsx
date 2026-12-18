import type {ReactNode} from 'react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconEdit} from '@sentry/icons/edit';
import {IconSentry} from '@sentry/icons/sentry';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useChecklistStep} from './checklistContext';
import {ChecklistSidebar} from './checklistSidebar';
import {openOrganizationAvatarModal} from './organizationAvatarModal';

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
        columns={{xs: '1fr', md: 'minmax(0, 1fr) minmax(0, 1fr)'}}
        rows={{xs: 'auto', md: 'minmax(0, 1fr)'}}
        minHeight="100vh"
        height={{xs: 'auto', md: '100vh'}}
        padding="lg"
        background="primary"
      >
        {/* The step starts at the top, level with the stages in the sidebar,
            and the pane scrolls when the step is taller than it. */}
        <Stack
          as="main"
          gap="3xl"
          background="primary"
          padding={{xs: 'xl', md: '3xl'}}
          overflowY={{xs: 'visible', md: 'auto'}}
        >
          <OrganizationMark />
          <Flex justify="center">
            <Stack width="100%" maxWidth="480px">
              {children}
            </Stack>
          </Flex>
        </Stack>
        <ChecklistSidebar />
      </Grid>
    </Container>
  );
}

/**
 * Whose setup this is: the Sentry mark, then the organization's name.
 */
function OrganizationMark() {
  return (
    <Flex align="center" gap="md" minWidth="0">
      <IconSentry size="lg" />
      <Flex align="center" gap="xs" minWidth="0">
        {/* Only a separator; screen readers would read out "slash". */}
        <Text aria-hidden size="xl" variant="muted">
          /
        </Text>
        <OrganizationName />
      </Flex>
    </Flex>
  );
}

/**
 * The organization's name, which opens the logo modal for members who can
 * change it.
 */
function OrganizationName() {
  const organization = useOrganization();
  // Regular weight even inside the button, which would make it bold.
  const name = (
    <Text size="xl" variant="muted" bold={false} ellipsis>
      {organization.name}
    </Text>
  );

  if (!organization.access.includes('org:write')) {
    return name;
  }

  // The hint is part of the button's name, so screen readers hear what the
  // click does, and touch screens, which cannot hover, always show it.
  return (
    // Hugs the button, so the hint shows only where a click opens the modal.
    <RevealOnHover minWidth="0">
      <Button variant="transparent" size="zero" onClick={openOrganizationAvatarModal}>
        <Flex align="center" gap="md" minWidth="0">
          {name}
          <RevealOnHover.Action>
            <Flex align="center" gap="xs">
              <IconEdit aria-hidden size="xs" variant="muted" />
              <Text size="sm" variant="muted">
                {t('Change logo')}
              </Text>
            </Flex>
          </RevealOnHover.Action>
        </Flex>
      </Button>
    </RevealOnHover>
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
   * Beside Back, at the start of the footer.
   */
  footerStart?: ReactNode;
}

/**
 * Frames one step: its title, the step itself, and the ways back and forward.
 */
export function ChecklistStep({
  children,
  footerEnd,
  footerStart,
  title,
}: ChecklistStepProps) {
  const {canGoBack, goBack} = useChecklistStep();
  const hasFooter = canGoBack || footerStart || footerEnd;

  return (
    <Stack as="section" aria-label={title} gap="2xl">
      <Heading as="h1" size="3xl" align="center">
        {title}
      </Heading>
      <Stack gap="lg">{children}</Stack>
      {hasFooter ? (
        // Back on the left and forward on the right, even when one is missing.
        <Flex justify="between" align="center" gap="md" wrap="wrap">
          <Flex align="center" gap="md">
            {canGoBack ? (
              <Button
                variant="transparent"
                icon={<IconArrow direction="left" />}
                onClick={goBack}
              >
                {t('Back')}
              </Button>
            ) : null}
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
