import {Fragment} from 'react';
import {useOverlayTriggerState} from '@react-stately/overlays';

import {BottomSheet} from '@sentry/scraps/bottomSheet';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

export function BasicDemo() {
  const state = useOverlayTriggerState({});

  return (
    <Fragment>
      <Button aria-haspopup="dialog" onClick={state.open}>
        Open details
      </Button>
      <BottomSheet state={state} aria-label="Project details">
        <Stack gap="lg" padding="xl" align="start">
          <Text>View the details for this project.</Text>
          <Button onClick={state.close}>Close</Button>
        </Stack>
      </BottomSheet>
    </Fragment>
  );
}

const projects = Array.from({length: 50}, (_, index) => `Project ${index + 1}`);

export function ScrollingDemo() {
  const state = useOverlayTriggerState({});

  return (
    <Fragment>
      <Button aria-haspopup="dialog" onClick={state.open}>
        View projects
      </Button>
      <BottomSheet state={state} aria-label="Projects">
        <Stack gap="md" padding="xl" align="start">
          {projects.map(project => (
            <Button key={project} onClick={state.close}>
              {project}
            </Button>
          ))}
        </Stack>
      </BottomSheet>
    </Fragment>
  );
}
