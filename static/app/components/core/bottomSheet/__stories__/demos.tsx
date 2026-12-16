import {Fragment, useState} from 'react';

import {BottomSheet} from '@sentry/scraps/bottomSheet';
import {Button} from '@sentry/scraps/button';
import {DrawerBody, DrawerHeader, useDrawer} from '@sentry/scraps/drawer';
import {InfoText} from '@sentry/scraps/info';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal/store';
import {Heading, Text} from '@sentry/scraps/text';

export function BasicDemo() {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <Fragment>
      <Button aria-haspopup="dialog" onClick={() => setIsOpen(true)}>
        Open details
      </Button>
      <BottomSheet isOpen={isOpen} onOpenChange={setIsOpen} aria-label="Project details">
        <Stack gap="lg" padding="xl" align="start">
          <Text>View the details for this project.</Text>
          <Button onClick={() => setIsOpen(false)}>Close</Button>
        </Stack>
      </BottomSheet>
    </Fragment>
  );
}

export function TooltipDemo() {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <Fragment>
      <Button aria-haspopup="dialog" onClick={() => setIsOpen(true)}>
        Open retention
      </Button>
      <BottomSheet isOpen={isOpen} onOpenChange={setIsOpen} aria-label="Retention">
        <Stack gap="lg" padding="xl" align="start">
          <Text>
            Events are kept for{' '}
            <InfoText
              title={
                <Fragment>
                  Your plan sets the retention period.{' '}
                  <ExternalLink href="https://docs.sentry.io/pricing/">
                    Compare plans
                  </ExternalLink>
                </Fragment>
              }
            >
              90 days
            </InfoText>
            .
          </Text>
          <Button onClick={() => setIsOpen(false)}>Close</Button>
        </Stack>
      </BottomSheet>
    </Fragment>
  );
}

const projects = Array.from({length: 50}, (_, index) => `Project ${index + 1}`);

export function ScrollingDemo() {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <Fragment>
      <Button aria-haspopup="dialog" onClick={() => setIsOpen(true)}>
        View projects
      </Button>
      <BottomSheet isOpen={isOpen} onOpenChange={setIsOpen} aria-label="Projects">
        <Stack gap="md" padding="xl" align="start">
          {projects.map(project => (
            <Button key={project} onClick={() => setIsOpen(false)}>
              {project}
            </Button>
          ))}
        </Stack>
      </BottomSheet>
    </Fragment>
  );
}

export function ModalDemo() {
  const {openModal} = useModal();

  return (
    <Button
      onClick={() =>
        openModal(({Header, Body}) => (
          <Fragment>
            <Header closeButton>
              <Heading as="h4">Project settings</Heading>
            </Header>
            <Body>
              <Stack gap="lg" align="start">
                <Text>Open a bottom sheet from inside this modal.</Text>
                <BasicDemo />
              </Stack>
            </Body>
          </Fragment>
        ))
      }
    >
      Open modal
    </Button>
  );
}

export function DrawerDemo() {
  const {openDrawer} = useDrawer();

  return (
    <Button
      onClick={() =>
        openDrawer(
          () => (
            <Fragment>
              <DrawerHeader>Project settings</DrawerHeader>
              <DrawerBody>
                <Stack gap="lg" align="start">
                  <Text>Open a bottom sheet from inside this drawer.</Text>
                  <BasicDemo />
                </Stack>
              </DrawerBody>
            </Fragment>
          ),
          {ariaLabel: 'Project settings'}
        )
      }
    >
      Open drawer
    </Button>
  );
}
