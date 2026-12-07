import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

/**
 * Used in new inbox
 * Renders the project badge and short name
 */

type Props = {shortId: string; avatar?: React.ReactNode; className?: string};

export function ShortId({shortId, avatar, className}: Props) {
  return (
    <Flex align="center" gap="xs" className={className}>
      {avatar && (
        <Flex align="center" flexShrink={0}>
          {avatar}
        </Flex>
      )}
      <Text size="xs" variant="inherit" ellipsis>
        {shortId}
      </Text>
    </Flex>
  );
}
