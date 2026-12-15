import {BottomSheetPanel} from '@sentry/scraps/bottomSheet/bottomSheet';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

const projects = Array.from({length: 30}, (_, index) => `Project ${index + 1}`);

describe('BottomSheet', () => {
  it.snapshot('short content', () => (
    <Container width="390px" paddingTop="xl">
      <BottomSheetPanel>
        <Stack gap="md" padding="xl">
          <Text bold>Project details</Text>
          <Text>View the details for this project.</Text>
        </Stack>
      </BottomSheetPanel>
    </Container>
  ));

  it.snapshot('long content is cut off at the max height', () => (
    <Container width="390px" paddingTop="xl">
      <BottomSheetPanel maxHeight="320px">
        <Stack gap="md" padding="xl">
          {projects.map(project => (
            <Text key={project}>{project}</Text>
          ))}
        </Stack>
      </BottomSheetPanel>
    </Container>
  ));
});
