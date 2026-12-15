import {Fragment} from 'react';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ModalBody, ModalFooter, useModal} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

export function BasicDemo() {
  const {openModal} = useModal();
  return (
    <Button
      onClick={() =>
        openModal(({Header, Body, Footer, closeModal}) => (
          <Fragment>
            <Header closeButton>
              <Heading as="h4">Example Modal</Heading>
            </Header>
            <Body>This is the modal content.</Body>
            <Footer>
              <Button variant="primary" onClick={closeModal}>
                Done
              </Button>
            </Footer>
          </Fragment>
        ))
      }
    >
      Open Modal
    </Button>
  );
}

export function CloseEventsDemo() {
  const {openModal} = useModal();
  return (
    <Flex gap="sm">
      <Button
        onClick={() =>
          openModal(
            ({Header, Body}) => (
              <Fragment>
                <Header closeButton>
                  <Heading as="h4">Escape Only</Heading>
                </Header>
                <Body>Clicking outside will not close this modal.</Body>
              </Fragment>
            ),
            {closeEvents: 'escape-key'}
          )
        }
      >
        Escape Only
      </Button>
      <Button
        onClick={() =>
          openModal(
            ({Header, Body, Footer, closeModal}) => (
              <Fragment>
                <Header>
                  <Heading as="h4">No Auto-Close</Heading>
                </Header>
                <Body>This modal can only be closed via the button below.</Body>
                <Footer>
                  <Button variant="primary" onClick={closeModal}>
                    Close
                  </Button>
                </Footer>
              </Fragment>
            ),
            {closeEvents: 'none'}
          )
        }
      >
        Manual Close Only
      </Button>
    </Flex>
  );
}

export function HookDemo() {
  const {openModal, closeModal, isOpen} = useModal();
  return (
    <Flex gap="sm" align="center">
      <Button
        onClick={() =>
          openModal(({Header, Body}) => (
            <Fragment>
              <Header closeButton>
                <Heading as="h4">Hook Demo</Heading>
              </Header>
              <Body>Opened via useModal() hook.</Body>
            </Fragment>
          ))
        }
      >
        Open
      </Button>
      <Button onClick={closeModal} disabled={!isOpen}>
        Close from Outside
      </Button>
    </Flex>
  );
}

export function SubComponentsDemo() {
  return (
    <Stack gap="md">
      <ModalBody>
        This is a standalone ModalBody — useful for previewing styles outside a modal.
      </ModalBody>
      <ModalFooter>
        <Button variant="secondary">Cancel</Button>
        <Button variant="primary">Confirm</Button>
      </ModalFooter>
    </Stack>
  );
}
