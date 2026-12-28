import {Grid} from '@sentry/scraps/layout';

import {TimeField} from 'sentry/components/calendar';
import {t} from 'sentry/locale';

interface TimePickerProps {
  /**
   * Time in 24-hour format, e.g. 21:00
   */
  end: string;
  hasErrors: boolean;
  onChangeEnd: (time: string) => void;
  onChangeStart: (time: string) => void;
  /**
   * Time in 24-hour format, e.g. 21:00
   */
  start: string;
}

export function TimePicker({
  start,
  end,
  onChangeStart,
  onChangeEnd,
  hasErrors,
}: TimePickerProps) {
  return (
    <Grid columns="1fr 1fr" gap="md" align="center" width="100%">
      <TimeField
        aria-label={t('Start time')}
        size="xs"
        value={start}
        aria-invalid={hasErrors}
        onChange={onChangeStart}
      />
      <TimeField
        aria-label={t('End time')}
        size="xs"
        value={end}
        aria-invalid={hasErrors}
        onChange={onChangeEnd}
      />
    </Grid>
  );
}
