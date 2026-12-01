import {Flex, Surface} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

describe('Surface', () => {
  it.snapshot(
    'overlay borders',
    () => (
      <Flex gap="md" padding="md" wrap="wrap" width="560px" background="secondary">
        <Surface variant="overlay" padding="md">
          <Text size="sm">default</Text>
        </Surface>
        <Surface variant="overlay" padding="md" borderWidth="xl">
          <Text size="sm">width xl</Text>
        </Surface>
        <Surface variant="overlay" padding="md" borderTopColor="danger.vibrant">
          <Text size="sm">danger top</Text>
        </Surface>
      </Flex>
    ),
    {tags: {area: 'core'}}
  );
});
