import styled from '@emotion/styled';
import {useMutation} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';
import {z} from 'zod';

import {Alert, AlertLink} from '@sentry/scraps/alert';
import {ProjectAvatar} from '@sentry/scraps/avatar';
import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  useStore,
  type FieldErrors,
} from '@sentry/scraps/form';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {timezoneOptions} from 'sentry/data/timezones';
import {t, tct, tn} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {
  DEFAULT_CHECKIN_MARGIN,
  DEFAULT_MAX_RUNTIME,
  MAX_RUNTIME_LIMIT,
} from 'sentry/utils/monitor/cron';
import {isRecord} from 'sentry/utils/object/isRecord';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {slugify} from 'sentry/utils/slugify';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOwnerOptions} from 'sentry/utils/useOwnerOptions';
import {useOwners} from 'sentry/utils/useOwners';
import {makeAlertsPathname} from 'sentry/views/alerts/pathnames';
import type {Monitor} from 'sentry/views/insights/crons/types';
import {ScheduleType} from 'sentry/views/insights/crons/types';
import {getScheduleIntervals} from 'sentry/views/insights/crons/utils';
import {crontabAsText} from 'sentry/views/insights/crons/utils/crontabAsText';

const SCHEDULE_OPTIONS = [
  {value: ScheduleType.CRONTAB, label: t('Crontab')},
  {value: ScheduleType.INTERVAL, label: t('Interval')},
];

const DEFAULT_CRONTAB = '0 0 * * *';
const DEFAULT_TIMEZONE = 'UTC';
const DEFAULT_INTERVAL_FREQUENCY = 1;
const DEFAULT_INTERVAL_UNIT = 'day';

const positiveIntegerError = t('Enter a whole number of 1 or more.');
const positiveIntegerSchema = z.int(positiveIntegerError).min(1, positiveIntegerError);

const schema = z.object({
  name: z.string().trim().min(1, t('Enter a name')),
  slug: z.string(),
  project: z.string(),
  owner: z.string().nullable(),
  config: z.object({
    scheduleType: z.enum(ScheduleType),
    schedule: z.string(),
    timezone: z.string(),
    scheduleFrequency: z.number().nullable(),
    scheduleInterval: z.string(),
    checkinMargin: positiveIntegerSchema.nullable(),
    maxRuntime: positiveIntegerSchema
      .max(MAX_RUNTIME_LIMIT, t('Enter no more than %s minutes.', MAX_RUNTIME_LIMIT))
      .nullable(),
    failureIssueThreshold: positiveIntegerSchema.nullable(),
    recoveryThreshold: positiveIntegerSchema.nullable(),
  }),
});

type MonitorFormValues = z.infer<typeof schema>;

/**
 * The monitor endpoints accept camelCase config keys.
 */
type MonitorPayload = {
  config: {
    checkinMargin: number | null;
    failureIssueThreshold: number | null;
    maxRuntime: number | null;
    recoveryThreshold: number | null;
    schedule: string | [number, string];
    scheduleType: ScheduleType;
    timezone?: string;
  };
  name: string;
  owner: string | null;
  project: string;
  slug: string;
};

type FieldName = keyof FieldErrors<MonitorFormValues>;

/**
 * The fields on screen, which depend on the schedule type.
 */
function getVisibleFields(values: MonitorFormValues): FieldName[] {
  return [
    'name',
    'slug',
    'project',
    'owner',
    'config.scheduleType',
    ...(values.config.scheduleType === ScheduleType.INTERVAL
      ? (['config.scheduleFrequency', 'config.scheduleInterval'] as const)
      : (['config.schedule', 'config.timezone'] as const)),
    'config.checkinMargin',
    'config.maxRuntime',
    'config.failureIssueThreshold',
    'config.recoveryThreshold',
  ];
}

function firstErrorMessage(value: unknown) {
  const message: unknown = Array.isArray(value) ? value[0] : value;
  return typeof message === 'string' ? message : undefined;
}

/**
 * Collects every error message in the response. The API nests config errors
 * under `config`; those go to the matching `config.*` name, and schedule errors
 * go to whichever schedule input is showing.
 */
function getResponseErrors(error: RequestError, values: MonitorFormValues) {
  const errors = new Map<string, string>();
  for (const [key, value] of Object.entries(error.responseJSON ?? {})) {
    if (key !== 'config' || !isRecord(value)) {
      const message = firstErrorMessage(value);
      if (message) {
        errors.set(key, message);
      }
      continue;
    }
    for (const [configKey, configValue] of Object.entries(value)) {
      const message = firstErrorMessage(configValue);
      if (!message) {
        continue;
      }
      const name =
        configKey === 'schedule' && values.config.scheduleType === ScheduleType.INTERVAL
          ? 'config.scheduleFrequency'
          : `config.${configKey}`;
      errors.set(name, message);
    }
  }
  return errors;
}

function formValuesToPayload(values: MonitorFormValues): MonitorPayload {
  const {config} = values;
  const commonConfig = {
    scheduleType: config.scheduleType,
    checkinMargin: config.checkinMargin,
    maxRuntime: config.maxRuntime,
    failureIssueThreshold: config.failureIssueThreshold,
    recoveryThreshold: config.recoveryThreshold,
  };

  return {
    name: values.name,
    slug: values.slug,
    project: values.project,
    owner: values.owner,
    config:
      config.scheduleType === ScheduleType.INTERVAL
        ? {
            ...commonConfig,
            // The frequency field rejects an empty value before submit
            schedule: [config.scheduleFrequency!, config.scheduleInterval],
          }
        : {...commonConfig, schedule: config.schedule, timezone: config.timezone},
  };
}

function getMonitorOwner(monitor: Monitor) {
  return monitor.owner ? `${monitor.owner.type}:${monitor.owner.id}` : null;
}

function getDefaultValues(monitor: Monitor): MonitorFormValues {
  const {config} = monitor;
  const isInterval = config.schedule_type === ScheduleType.INTERVAL;

  return {
    name: monitor.name,
    slug: monitor.slug,
    project: monitor.project.slug,
    owner: getMonitorOwner(monitor),
    config: {
      scheduleType: config.schedule_type ?? ScheduleType.CRONTAB,
      schedule: isInterval ? DEFAULT_CRONTAB : config.schedule,
      timezone: (isInterval ? null : config.timezone) ?? DEFAULT_TIMEZONE,
      scheduleFrequency: isInterval ? config.schedule[0] : DEFAULT_INTERVAL_FREQUENCY,
      scheduleInterval: isInterval ? config.schedule[1] : DEFAULT_INTERVAL_UNIT,
      checkinMargin: config.checkin_margin,
      maxRuntime: config.max_runtime,
      failureIssueThreshold: config.failure_issue_threshold ?? null,
      recoveryThreshold: config.recovery_threshold ?? null,
    },
  };
}

type Props = {monitor: Monitor; onSubmitSuccess: (monitor: Monitor) => void};

export function MonitorForm({monitor, onSubmitSuccess}: Props) {
  const organization = useOrganization();

  const mutation = useMutation({
    mutationFn: (data: MonitorPayload) =>
      fetchMutation<Monitor>({
        url: getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/monitors/$monitorIdOrSlug/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              projectIdOrSlug: monitor.project.slug,
              monitorIdOrSlug: monitor.slug,
            },
          }
        ),
        method: 'PUT',
        data,
      }),
    onSuccess: data => onSubmitSuccess(data),
    onError: error => {
      if (!(error instanceof RequestError)) {
        toast.error(getRequestErrorUserMessage(error, t('Unable to save monitor.')));
        return;
      }

      const errors = getResponseErrors(error, form.state.values);
      const fieldErrors: FieldErrors<MonitorFormValues> = {};
      for (const name of getVisibleFields(form.state.values)) {
        const message = errors.get(name);
        if (message) {
          fieldErrors[name] = {message};
          errors.delete(name);
        }
      }
      setFieldErrors(form, fieldErrors);

      // Errors with no field on screen would otherwise go unseen
      if (errors.size > 0 || Object.keys(fieldErrors).length === 0) {
        const [message] = errors.values();
        toast.error(
          message ?? getRequestErrorUserMessage(error, t('Unable to save monitor.'))
        );
      }
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: getDefaultValues(monitor),
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const payload = formValuesToPayload(value);
      // Saving sends the whole config, which marks the monitor as no longer
      // managed in code, so skip the request when nothing changed
      if (isEqual(payload, formValuesToPayload(getDefaultValues(monitor)))) {
        onSubmitSuccess(monitor);
        return;
      }
      return mutation.mutateAsync(payload).catch(() => {});
    },
  });

  // Keep the selected owner loaded, so a member found by search still shows
  // after the search resets
  const owner = useStore(form.store, state => state.values.owner);
  const {teams, members, fetching, onTeamSearch, onMemberSearch} = useOwners({
    currentValue: owner ? [owner] : undefined,
  });
  const ownerOptions = useOwnerOptions({teams, members, avatarProps: {size: 20}});

  return (
    <form.AppForm form={form}>
      <Stack gap="2xl" paddingBottom="xl">
        <Stack gap="xl" width="800px">
          {monitor.isUpserting && (
            <Alert variant="warning">
              {t(
                'This monitor is managed in code and updates automatically with each check-in. Changes made here may be overwritten!'
              )}
            </Alert>
          )}
          <List symbol="colored-numeric" gap="3xl">
            <FormSection
              title={t('Add a name and project')}
              description={t('The name will show up in notifications.')}
            >
              <form.AppField name="name">
                {field => (
                  <field.Layout.Stack label={t('Name')} required>
                    <field.Input
                      placeholder={t('My Cron Job')}
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Stack>
                )}
              </form.AppField>
              <form.AppField
                name="slug"
                validators={{onDynamic: z.string().trim().min(1, t('Enter a slug'))}}
              >
                {field => (
                  <field.Layout.Stack
                    label={t('Slug')}
                    hintText={tct(
                      'The [strong:monitor-slug] is used to uniquely identify your monitor within your organization. Changing this slug will require updates to any instrumented check-in calls.',
                      {strong: <strong />}
                    )}
                    required
                  >
                    <field.Input
                      placeholder={t('monitor-slug')}
                      value={field.state.value}
                      onChange={value => field.handleChange(slugify(value))}
                    />
                  </field.Layout.Stack>
                )}
              </form.AppField>
              <form.AppField name="project">
                {field => (
                  <field.Layout.Stack label={t('Project')} required>
                    <field.Select
                      disabled={t('Existing monitors cannot be moved between projects')}
                      placeholder={t('Choose Project')}
                      value={field.state.value}
                      onChange={field.handleChange}
                      options={[
                        {
                          value: monitor.project.slug,
                          label: monitor.project.slug,
                          leadingItems: (
                            <ProjectAvatar project={monitor.project} size={20} />
                          ),
                        },
                      ]}
                    />
                  </field.Layout.Stack>
                )}
              </form.AppField>
            </FormSection>

            <FormSection
              title={t('Set your schedule')}
              description={tct(
                'You can use [link:the crontab syntax] or our interval schedule.',
                {link: <ExternalLink href="https://en.wikipedia.org/wiki/Cron" />}
              )}
            >
              <form.AppField name="config.scheduleType">
                {field => (
                  <field.Select
                    aria-label={t('Schedule Type')}
                    options={SCHEDULE_OPTIONS}
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                )}
              </form.AppField>
              <form.Subscribe selector={state => state.values.config}>
                {config => {
                  if (config.scheduleType === ScheduleType.INTERVAL) {
                    return (
                      <Grid columns="auto 1fr 2fr" align="center" gap="md">
                        <Text bold variant="muted">
                          {t('Every')}
                        </Text>
                        <form.AppField
                          name="config.scheduleFrequency"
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
                        <form.AppField name="config.scheduleInterval">
                          {field => (
                            <field.Select
                              aria-label={t('Interval Type')}
                              options={getScheduleIntervals(
                                config.scheduleFrequency ?? DEFAULT_INTERVAL_FREQUENCY
                              )}
                              value={field.state.value}
                              onChange={field.handleChange}
                            />
                          )}
                        </form.AppField>
                      </Grid>
                    );
                  }

                  const parsedSchedule = crontabAsText(config.schedule);
                  return (
                    <Grid columns="1fr 2fr" align="center" gap="md">
                      <form.AppField
                        name="config.schedule"
                        validators={{
                          onDynamic: z
                            .string()
                            .trim()
                            .min(1, t('Enter a crontab schedule.')),
                        }}
                      >
                        {field => (
                          <field.Input
                            aria-label={t('Crontab Schedule')}
                            aria-required
                            monospace
                            placeholder="* * * * *"
                            value={field.state.value}
                            // Crontab schedules are ASCII only
                            onChange={value =>
                              field.handleChange(value.replace(/\P{ASCII}/gu, ''))
                            }
                          />
                        )}
                      </form.AppField>
                      <form.AppField name="config.timezone">
                        {field => (
                          <field.Select
                            aria-label={t('Timezone')}
                            options={timezoneOptions}
                            value={field.state.value}
                            onChange={field.handleChange}
                          />
                        )}
                      </form.AppField>
                      {parsedSchedule && (
                        <Container column="1 / -1">
                          <Text size="xs" monospace variant="muted">
                            "{parsedSchedule}"
                          </Text>
                        </Container>
                      )}
                    </Grid>
                  );
                }}
              </form.Subscribe>
            </FormSection>

            <FormSection
              title={t('Set margins')}
              description={t('Configure when we mark your monitor as failed or missed.')}
            >
              <form.FieldGroup>
                <form.AppField name="config.checkinMargin">
                  {field => (
                    <field.Layout.Row
                      label={t('Grace Period')}
                      hintText={t(
                        'Number of minutes before a check-in is considered missed.'
                      )}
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
                <form.AppField name="config.maxRuntime">
                  {field => (
                    <field.Layout.Row
                      label={t('Max Runtime')}
                      hintText={t(
                        'Number of minutes before an in-progress check-in is marked timed out. The maximum is 10080 minutes (7 days).'
                      )}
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
              </form.FieldGroup>
            </FormSection>

            <FormSection
              title={t('Set thresholds')}
              description={t('Configure when an issue is created or resolved.')}
            >
              <form.FieldGroup>
                <form.AppField name="config.failureIssueThreshold">
                  {field => (
                    <field.Layout.Row
                      label={t('Failure Tolerance')}
                      hintText={t(
                        'Create a new issue when this many consecutive missed or error check-ins are processed.'
                      )}
                    >
                      <field.Number
                        min={1}
                        placeholder="1"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
                <form.AppField name="config.recoveryThreshold">
                  {field => (
                    <field.Layout.Row
                      label={t('Recovery Tolerance')}
                      hintText={t(
                        'Resolve the issue when this many consecutive healthy check-ins are processed.'
                      )}
                    >
                      <field.Number
                        min={1}
                        placeholder="1"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              </form.FieldGroup>
            </FormSection>

            <FormSection
              title={t('Set Owner')}
              description={t(
                'Choose a team or member as the monitor owner. Issues created will be automatically assigned to the owner.'
              )}
            >
              <form.FieldGroup>
                <form.AppField name="owner">
                  {field => (
                    <field.Layout.Row
                      label={t('Owner')}
                      hintText={t('Automatically assign issues to a team or user.')}
                    >
                      {/* field.Select takes a flat option list, and owner options are grouped into teams and members */}
                      <field.Base<HTMLInputElement>>
                        {(props, {indicator}) => (
                          <Container flex={1} minWidth={0}>
                            <Select
                              id={props.id}
                              name={props.name}
                              aria-invalid={props['aria-invalid']}
                              aria-describedby={props['aria-describedby']}
                              inputRef={props.ref}
                              onBlur={props.onBlur}
                              disabled={props.disabled}
                              placeholder={t('Choose Teams and Members')}
                              clearable
                              value={field.state.value}
                              onChange={option =>
                                field.handleChange(option?.value ?? null)
                              }
                              onInputChange={value => {
                                onMemberSearch(value);
                                onTeamSearch(value);
                              }}
                              isLoading={fetching}
                              options={ownerOptions}
                              trailingItems={indicator}
                            />
                          </Container>
                        )}
                      </field.Base>
                    </field.Layout.Row>
                  )}
                </form.AppField>
              </form.FieldGroup>
            </FormSection>

            {!!monitor.config.alert_rule_id && (
              <FormSection
                title={t('Notifications')}
                description={t('Manage notification configuration in Alerts.')}
              >
                <AlertLink
                  variant="muted"
                  to={makeAlertsPathname({
                    path: `/rules/${monitor.project.slug}/${monitor.config.alert_rule_id}/`,
                    organization,
                  })}
                >
                  {t('Customize notification configuration in Alerts')}
                </AlertLink>
              </FormSection>
            )}
          </List>
        </Stack>
        <Flex justify="end" borderTopColor="secondary" paddingTop="xl">
          <form.SubmitButton>{t('Save Changes')}</form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}

type FormSectionProps = {
  children: React.ReactNode;
  description: React.ReactNode;
  title: React.ReactNode;
};

function FormSection({title, description, children}: FormSectionProps) {
  return (
    <SectionItem>
      <Stack gap="md">
        <Stack gap="xs">
          <Text as="div" size="xl" bold density="compressed">
            {title}
          </Text>
          <Text variant="muted">{description}</Text>
        </Stack>
        {children}
      </Stack>
    </SectionItem>
  );
}

// The list centers its number on --list-item-line-height. A 24px line (xl at
// default density) drops the number 2px below the 20px heading's center, onto
// its lowercase letters, which reads as centered. `&&` outranks the list's
// `> li` rule.
const SectionItem = styled(ListItem)`
  && {
    --list-item-line-height: calc(
      ${p => p.theme.font.size.xl} * ${p => p.theme.font.lineHeight.default}
    );
  }
`;
