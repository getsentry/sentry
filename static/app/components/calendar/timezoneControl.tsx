import {formatTimezone, useTimezone} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

interface TimezoneControlProps {
  /**
   * The moment to name the user's timezone for, since it can depend on daylight saving.
   */
  date: Date;
  onChange: (utc: boolean) => void;
  utc: boolean;
}

/**
 * Switches a picker between the user's timezone and UTC, which are named like in the
 * `RelativeTime` card. Show the same moment in the other timezone when it changes.
 */
export function TimezoneControl({date, utc, onChange}: TimezoneControlProps) {
  const timezone = useTimezone();
  const abbreviation = formatTimezone(date.getTime(), timezone);

  return (
    <Flex align="center" justify="between" gap="md" minHeight="28px">
      <Text size="sm" variant="muted">
        {t('Timezone')}
      </Text>
      {abbreviation === 'UTC' ? (
        <Text size="sm">UTC</Text>
      ) : (
        <SegmentedControl
          aria-label={t('Timezone')}
          size="xs"
          value={utc ? 'utc' : 'local'}
          onChange={value => onChange(value === 'utc')}
        >
          <SegmentedControl.Item
            key="local"
            tooltip={timezone}
            // Don't cover the fields above or the buttons below
            tooltipOptions={{position: 'left'}}
          >
            {abbreviation}
          </SegmentedControl.Item>
          <SegmentedControl.Item key="utc">UTC</SegmentedControl.Item>
        </SegmentedControl>
      )}
    </Flex>
  );
}
