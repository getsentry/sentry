import {useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {Input, type InputProps} from '@sentry/scraps/input';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {NumberInput} from '@sentry/scraps/numberInput';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {crontabAsText} from 'sentry/views/insights/crons/utils/crontabAsText';

import {
  changeScheduleKind,
  parseCrontab,
  toCrontab,
  type Schedule,
  type ScheduleKind,
} from './schedule';

export function isValidCrontab(crontab: string) {
  return (
    crontab.trim().split(/\s+/).length === 5 && crontabAsText(crontab.trim()) !== null
  );
}

const KIND_OPTIONS: Array<{label: string; value: ScheduleKind}> = [
  {value: 'hourly', label: t('Every hour')},
  {value: 'daily', label: t('Every day')},
  {value: 'weekly', label: t('On specific days')},
  {value: 'monthly', label: t('Every month')},
  {value: 'custom', label: t('Custom (crontab)')},
];

const WEEKDAYS = [
  {value: 1, label: t('Mon')},
  {value: 2, label: t('Tue')},
  {value: 3, label: t('Wed')},
  {value: 4, label: t('Thu')},
  {value: 5, label: t('Fri')},
  {value: 6, label: t('Sat')},
  {value: 0, label: t('Sun')},
];

function toTimeInputValue({hour, minute}: {hour: number; minute: number}) {
  return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
}

interface ScheduleFieldProps {
  onChange: (crontab: string) => void;
  value: string;
  disabled?: boolean;
  inputProps?: Omit<InputProps, 'value' | 'onChange' | 'disabled'>;
}

export function ScheduleField({
  value,
  onChange,
  disabled,
  inputProps,
}: ScheduleFieldProps) {
  const parsed = parseCrontab(value);
  // A crontab the picker could show stays in the crontab input while it's being typed
  const [editingCrontab, setEditingCrontab] = useState(parsed.kind === 'custom');
  const schedule: Schedule = editingCrontab ? {kind: 'custom', crontab: value} : parsed;

  const update = (next: Schedule) => onChange(toCrontab(next));

  return (
    <Stack gap="md" width="100%">
      <Grid columns={schedule.kind === 'custom' ? '1fr' : '1fr 1fr'} gap="md">
        <Select
          aria-label={t('Repeat')}
          value={schedule.kind}
          options={KIND_OPTIONS}
          disabled={disabled}
          onChange={option => {
            setEditingCrontab(option.value === 'custom');
            update(changeScheduleKind(parsed, option.value));
          }}
        />
        {schedule.kind === 'hourly' && (
          <NumberInput
            aria-label={t('Minutes past the hour')}
            min={0}
            max={59}
            value={schedule.minute}
            disabled={disabled}
            onChange={minute =>
              update({...schedule, minute: Number.isNaN(minute) ? 0 : minute})
            }
          />
        )}
        {(schedule.kind === 'daily' ||
          schedule.kind === 'weekly' ||
          schedule.kind === 'monthly') && (
          <Input
            aria-label={t('Time')}
            type="time"
            value={toTimeInputValue(schedule)}
            disabled={disabled}
            onChange={e => {
              const [hour, minute] = e.target.value.split(':').map(Number);
              // A cleared time input has no value
              if (hour !== undefined && minute !== undefined) {
                update({...schedule, hour, minute});
              }
            }}
          />
        )}
      </Grid>
      {schedule.kind === 'hourly' && (
        <Text size="sm" variant="muted">
          {t('Minutes past the hour.')}
        </Text>
      )}
      {schedule.kind === 'weekly' && (
        <Grid
          columns="repeat(7, minmax(0, 1fr))"
          gap="xs"
          role="group"
          aria-label={t('Days of the week')}
        >
          {WEEKDAYS.map(weekday => {
            const selected = schedule.weekdays.includes(weekday.value);
            const weekdays = selected
              ? schedule.weekdays.filter(day => day !== weekday.value)
              : [...schedule.weekdays, weekday.value].sort((a, b) => a - b);
            return (
              <Button
                key={weekday.value}
                size="sm"
                variant={selected ? 'primary' : 'secondary'}
                aria-pressed={selected}
                // A weekly schedule runs on at least one day
                disabled={disabled || weekdays.length === 0}
                onClick={() => update({...schedule, weekdays})}
              >
                {weekday.label}
              </Button>
            );
          })}
        </Grid>
      )}
      {schedule.kind === 'monthly' && (
        <Stack gap="xs">
          <Flex align="center" gap="md">
            <Text>{t('On day')}</Text>
            <Container width="96px">
              <NumberInput
                aria-label={t('Day of the month')}
                min={1}
                max={31}
                value={schedule.dayOfMonth}
                disabled={disabled}
                onChange={dayOfMonth =>
                  update({
                    ...schedule,
                    dayOfMonth: Number.isNaN(dayOfMonth) ? 1 : dayOfMonth,
                  })
                }
              />
            </Container>
            <Text>{t('of the month')}</Text>
          </Flex>
          {schedule.dayOfMonth > 28 && (
            <Text size="sm" variant="muted">
              {t('Months without day %s are skipped.', schedule.dayOfMonth)}
            </Text>
          )}
        </Stack>
      )}
      {schedule.kind === 'custom' && (
        <Stack gap="xs">
          <Input
            aria-label={t('Crontab Schedule')}
            monospace
            placeholder="* * * * *"
            {...inputProps}
            value={value}
            disabled={disabled}
            onChange={e =>
              // Pasted tabs become spaces, and only printable ASCII is kept
              onChange(e.target.value.replace(/\s/g, ' ').replace(/[^ -~]/g, ''))
            }
          />
          <Text size="sm" variant="muted">
            {tct('Uses [link:the crontab syntax].', {
              link: <ExternalLink href="https://en.wikipedia.org/wiki/Cron" />,
            })}
          </Text>
        </Stack>
      )}
    </Stack>
  );
}

export function ScheduleSummary({crontab}: {crontab: string}) {
  const summary = isValidCrontab(crontab) ? crontabAsText(crontab.trim()) : null;
  if (!summary) {
    return null;
  }
  return (
    <Text size="sm" variant="muted">
      {summary}
    </Text>
  );
}
