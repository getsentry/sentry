import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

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
    <Grid columns="1fr 1fr" gap="md">
      <LabeledTimeField
        label={t('Start time')}
        value={start}
        hasErrors={hasErrors}
        onChange={onChangeStart}
      />
      <LabeledTimeField
        label={t('End time')}
        value={end}
        hasErrors={hasErrors}
        onChange={onChangeEnd}
      />
    </Grid>
  );
}

interface LabeledTimeFieldProps {
  hasErrors: boolean;
  label: string;
  onChange: (time: string) => void;
  value: string;
}

function LabeledTimeField({label, value, hasErrors, onChange}: LabeledTimeFieldProps) {
  return (
    <Stack gap="xs">
      <Text size="sm" variant="muted" aria-hidden>
        {label}
      </Text>
      <TimeField
        aria-label={label}
        size="sm"
        value={value}
        aria-invalid={hasErrors}
        onChange={onChange}
      />
    </Stack>
  );
}
