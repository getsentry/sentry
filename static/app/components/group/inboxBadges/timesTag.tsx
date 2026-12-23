import {IconClock} from '@sentry/icons/clock';

import {Container, Flex} from '@sentry/scraps/layout';

import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';

/**
 * Used in new inbox
 * Renders the first & last seen times for a group or event with
 * a clock icon.
 */

type Props = {firstSeen: string; lastSeen: string};

export function TimesTag({lastSeen, firstSeen}: Props) {
  return (
    <Flex align="center" gap="xs">
      <IconClock size="xs" variant="muted" />
      <Flex align="center" gap="sm">
        {lastSeen && (
          <TimeSince
            tooltipPrefix={t('Last Seen')}
            date={lastSeen}
            suffix={t('ago')}
            unitStyle="short"
          />
        )}
        {firstSeen && (
          <Flex
            as="span"
            align="center"
            gap="sm"
            // Hide by viewport width; a container query would change where first seen appears.
            // oxlint-disable-next-line @sentry/scraps/prefer-container-responsive-props
            display={{zero: 'none', 'screen:md': 'flex'}}
          >
            {lastSeen && (
              <Container as="span" height="10px" borderLeftColor="secondary" />
            )}
            <TimeSince
              tooltipPrefix={t('First Seen')}
              date={firstSeen}
              suffix={t('old')}
              unitStyle="short"
            />
          </Flex>
        )}
      </Flex>
    </Flex>
  );
}
