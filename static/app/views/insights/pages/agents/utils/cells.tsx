import {IconFire} from '@sentry/icons/fire';

import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {Count} from 'sentry/components/count';

export function ErrorCell({value, target}: {value: number; target?: string}) {
  if (value === 0 || isNaN(value)) {
    return (
      <Text tabular variant="muted">
        0
      </Text>
    );
  }
  const count = (
    <Text tabular variant="danger">
      <Count value={value} />
    </Text>
  );
  return (
    <Flex align="center" gap="xs">
      {target ? <Link to={target}>{count}</Link> : count}
      <IconFire size="xs" variant="danger" />
    </Flex>
  );
}
