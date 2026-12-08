import {useTheme} from '@emotion/react';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

/**
 * Used in new inbox
 * Renders the project badge and short name
 */

type Props = {shortId: string; avatar?: React.ReactNode; className?: string};

export function ShortId({shortId, avatar, className}: Props) {
  const theme = useTheme();
  return (
    <Flex align="center" gap="xs" className={className}>
      {avatar && (
        <Flex align="center" flexShrink={0}>
          {avatar}
        </Flex>
      )}
      <Text
        size="xs"
        variant="inherit"
        ellipsis
        // Short IDs are all caps. Text trims to the font's ascent and descent,
        // and Rubik's descent is taller than the space above its caps, so the
        // caps sit above the avatar's center. Trimming to the cap height centers
        // them, and the equal padding keeps overshoot like Q's tail from being
        // clipped by the ellipsis overflow.
        style={{textBoxEdge: 'cap alphabetic', paddingBlock: theme.space['2xs']}}
      >
        {shortId}
      </Text>
    </Flex>
  );
}
