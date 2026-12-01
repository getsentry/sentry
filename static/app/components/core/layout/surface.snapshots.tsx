import {Flex, Surface} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

describe('Surface', () => {
  it.snapshot(
    'overlay borders',
    () => (
      <Flex gap="md" padding="md" wrap="wrap" width="560px" background="secondary">
        <Surface variant="overlay" padding="md">
          <Text size="sm">gray</Text>
        </Surface>
        <Surface variant="overlay" padding="md" borderWidth="xl">
          <Text size="sm">thick gray</Text>
        </Surface>
        <Surface variant="overlay" padding="md" borderTopColor="danger.vibrant">
          <Text size="sm">gray, red top</Text>
        </Surface>
      </Flex>
    ),
    {tags: {area: 'core'}}
  );
});
