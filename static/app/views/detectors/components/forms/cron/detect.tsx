import {z} from 'zod';

import {Container as LayoutContainer, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {
  FormSection,
  FormSectionSubHeading,
} from 'sentry/components/workflowEngine/ui/formSection';
import {timezoneOptions} from 'sentry/data/timezones';
import {t, tct, tn} from 'sentry/locale';
import {
  DEFAULT_CHECKIN_MARGIN,
  DEFAULT_MAX_RUNTIME,
  MAX_RUNTIME_LIMIT,
} from 'sentry/utils/monitor/cron';
import {ScheduleType} from 'sentry/views/insights/crons/types';
import {getScheduleIntervals} from 'sentry/views/insights/crons/utils';
import {crontabAsText} from 'sentry/views/insights/crons/utils/crontabAsText';

import {useCronDetectorForm, useCronDetectorFormField} from './fields';

const SCHEDULE_OPTIONS = [
  {value: ScheduleType.CRONTAB, label: t('Crontab')},
  {value: ScheduleType.INTERVAL, label: t('Interval')},
];
const MAX_FAILURE_THRESHOLD = 720;
const positiveIntegerError = t('Enter a whole number of 1 or more.');
const positiveIntegerSchema = z.int(positiveIntegerError).min(1, positiveIntegerError);
const minutesSchema = z.int(t('Enter a whole number of minutes.'));
const requiredMinutesSchema = minutesSchema.min(1, t('Enter at least 1 minute.'));

function Schedule() {
  const form = useCronDetectorForm();
  const scheduleCrontab = useCronDetectorFormField('scheduleCrontab');
  const intervalValue = useCronDetectorFormField('scheduleIntervalValue');
  const scheduleType = useCronDetectorFormField('scheduleType');
  const isCrontab = scheduleType === ScheduleType.CRONTAB;
  const parsedSchedule = isCrontab ? crontabAsText(scheduleCrontab) : null;

  return (
    <Stack gap="md">
      <Text bold>{t('Schedule')}</Text>
      <Text size="sm" variant="muted">
        {tct('You can use [link:the crontab syntax] or our interval schedule.', {
          link: <ExternalLink href="https://en.wikipedia.org/wiki/Cron" />,
        })}
      </Text>
      <LayoutContainer containerType="inline-size">
        <Grid
          columns={
            isCrontab
              ? {
                  zero: 'minmax(0, 1fr)',
                  '3xs': '120px minmax(0, 1fr)',
                  sm: '120px minmax(0, 1fr) 200px',
                }
              : {
                  zero: 'minmax(0, 1fr)',
                  '3xs': '120px max-content 80px',
                  '2xs': '120px max-content 120px',
                }
          }
          gap="md"
          align="center"
        >
          <form.AppField name="scheduleType">
            {field => (
              <field.Select
                aria-label={t('Schedule Type')}
                options={SCHEDULE_OPTIONS}
                value={field.state.value}
                onChange={field.handleChange}
              />
            )}
          </form.AppField>
          {isCrontab ? (
            <form.AppField
              name="scheduleCrontab"
              validators={{
                onDynamic: z.string().trim().min(1, t('Enter a crontab schedule.')),
              }}
            >
              {field => (
                <field.Input
                  aria-label={t('Crontab Schedule')}
                  aria-required
                  monospace
                  placeholder="* * * * *"
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              )}
            </form.AppField>
          ) : (
            <Grid
              columns={{
                zero: 'max-content minmax(0, 1fr)',
                '3xs': 'max-content 60px',
                '2xs': 'max-content 80px',
              }}
              align="center"
              gap="md"
            >
              <Text bold variant="secondary">
                {t('Every')}
              </Text>
              <form.AppField
                name="scheduleIntervalValue"
                validators={{onDynamic: positiveIntegerSchema}}
              >
                {field => (
                  <field.Number
                    aria-label={t('Interval Frequency')}
                    aria-required
                    min={1}
                    placeholder="e.g. 1"
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                )}
              </form.AppField>
            </Grid>
          )}
          {isCrontab ? (
            <LayoutContainer column={{zero: '1 / -1', sm: 'auto'}}>
              <form.AppField
                name="timezone"
                validators={{onDynamic: z.string().min(1, t('Select a timezone.'))}}
              >
                {field => (
                  <field.Select
                    aria-label={t('Timezone')}
                    options={timezoneOptions}
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                )}
              </form.AppField>
            </LayoutContainer>
          ) : (
            <form.AppField name="scheduleIntervalUnit">
              {field => (
                <field.Select
                  aria-label={t('Interval Type')}
                  options={getScheduleIntervals(intervalValue ?? 1)}
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              )}
            </form.AppField>
          )}
        </Grid>
      </LayoutContainer>
      {parsedSchedule && (
        <Text size="xs" monospace variant="secondary">
          "{parsedSchedule}"
        </Text>
      )}
    </Stack>
  );
}

function Margins() {
  const form = useCronDetectorForm();

  return (
    <Stack gap="md">
      <FormSectionSubHeading>{t('Set margins')}</FormSectionSubHeading>
      <form.AppField
        name="checkinMargin"
        validators={{
          onDynamic: minutesSchema.min(0, t('Enter 0 or more minutes.')).nullable(),
        }}
      >
        {field => (
          <field.Layout.Row
            label={t('Grace Period')}
            hintText={t('Number of minutes before a check-in is considered missed.')}
            padding="0"
          >
            <field.Number
              min={1}
              placeholder={tn(
                'Defaults to %s minute',
                'Defaults to %s minutes',
                DEFAULT_CHECKIN_MARGIN
              )}
              value={field.state.value}
              onChange={field.handleChange}
            />
          </field.Layout.Row>
        )}
      </form.AppField>
      <form.AppField
        name="maxRuntime"
        validators={{
          onDynamic: requiredMinutesSchema
            .max(
              MAX_RUNTIME_LIMIT,
              t('Enter no more than %s minutes.', MAX_RUNTIME_LIMIT)
            )
            .nullable(),
        }}
      >
        {field => (
          <field.Layout.Row
            label={t('Max Runtime')}
            hintText={t(
              'Number of minutes before an in-progress check-in is marked timed out. The maximum is 10080 minutes (7 days).'
            )}
            padding="0"
          >
            <field.Number
              min={1}
              max={MAX_RUNTIME_LIMIT}
              placeholder={tn(
                'Defaults to %s minute',
                'Defaults to %s minutes',
                DEFAULT_MAX_RUNTIME
              )}
              value={field.state.value}
              onChange={field.handleChange}
            />
          </field.Layout.Row>
        )}
      </form.AppField>
    </Stack>
  );
}

function Thresholds() {
  const form = useCronDetectorForm();

  return (
    <Stack gap="md">
      <FormSectionSubHeading>{t('Set thresholds')}</FormSectionSubHeading>
      <form.AppField
        name="failureIssueThreshold"
        validators={{
          onDynamic: positiveIntegerSchema
            .max(
              MAX_FAILURE_THRESHOLD,
              t('Enter no more than %s check-ins.', MAX_FAILURE_THRESHOLD)
            )
            .nullable(),
        }}
      >
        {field => (
          <field.Layout.Row
            label={t('Failure Tolerance')}
            hintText={t(
              'Create a new issue when this many consecutive missed or error check-ins are processed.'
            )}
            padding="0"
          >
            <field.Number
              min={1}
              max={MAX_FAILURE_THRESHOLD}
              placeholder="1"
              value={field.state.value}
              onChange={field.handleChange}
            />
          </field.Layout.Row>
        )}
      </form.AppField>
    </Stack>
  );
}

export function CronDetectorFormDetectSection({step}: {step?: number}) {
  return (
    <Container>
      <FormSection step={step} title={t('Issue Detection')}>
        <Schedule />
        <Separator orientation="horizontal" />
        <Margins />
        <Separator orientation="horizontal" />
        <Thresholds />
      </FormSection>
    </Container>
  );
}
