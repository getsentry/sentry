import {Fragment, useMemo} from 'react';
import styled from '@emotion/styled';
import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Alert, AlertLink} from '@sentry/scraps/alert';
import {ProjectAvatar} from '@sentry/scraps/avatar';
import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  type FieldErrors,
} from '@sentry/scraps/form';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {timezoneOptions} from 'sentry/data/timezones';
import {t, tct, tn} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import type {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {
  DEFAULT_CHECKIN_MARGIN,
  DEFAULT_MAX_RUNTIME,
  MAX_RUNTIME_LIMIT,
} from 'sentry/utils/monitor/cron';
import {isRecord} from 'sentry/utils/object/isRecord';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {slugify} from 'sentry/utils/slugify';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOwnerOptions} from 'sentry/utils/useOwnerOptions';
import {useOwners} from 'sentry/utils/useOwners';
import {useProjects} from 'sentry/utils/useProjects';
import {makeAlertsPathname} from 'sentry/views/alerts/pathnames';
import type {Monitor} from 'sentry/views/insights/crons/types';
import {ScheduleType} from 'sentry/views/insights/crons/types';
import {getScheduleIntervals} from 'sentry/views/insights/crons/utils';
import {crontabAsText} from 'sentry/views/insights/crons/utils/crontabAsText';

import {platformsWithGuides} from './monitorQuickStartGuide';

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
  project: z.string().min(1, t('Select a project')),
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
  slug?: string;
};

const CONFIG_ERROR_KEYS = [
  'scheduleType',
  'schedule',
  'timezone',
  'checkinMargin',
  'maxRuntime',
  'failureIssueThreshold',
  'recoveryThreshold',
] as const;

function firstErrorMessage(value: unknown) {
  const message = Array.isArray(value) ? value[0] : value;
  return typeof message === 'string' ? message : undefined;
}

/**
 * The API nests config errors under `config`. Put them on the matching
 * `config.*` fields, and put schedule errors on whichever schedule input is
 * showing.
 */
function getConfigFieldErrors(error: RequestError, values: MonitorFormValues) {
  const fieldErrors: FieldErrors<MonitorFormValues> = {};
  const config = error.responseJSON?.config;
  if (!isRecord(config)) {
    return fieldErrors;
  }

  for (const key of CONFIG_ERROR_KEYS) {
    const message = firstErrorMessage(config[key]);
    if (!message) {
      continue;
    }
    const name =
      key === 'schedule' && values.config.scheduleType === ScheduleType.INTERVAL
        ? 'config.scheduleFrequency'
        : (`config.${key}` as const);
    fieldErrors[name] = {message};
  }

  return fieldErrors;
}

function formValuesToPayload(
  values: MonitorFormValues,
  includeSlug: boolean
): MonitorPayload {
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
    ...(includeSlug ? {slug: values.slug} : {}),
    project: values.project,
    owner: values.owner,
    config:
      config.scheduleType === ScheduleType.INTERVAL
        ? {
            ...commonConfig,
            schedule: [
              config.scheduleFrequency ?? DEFAULT_INTERVAL_FREQUENCY,
              config.scheduleInterval,
            ],
          }
        : {...commonConfig, schedule: config.schedule, timezone: config.timezone},
  };
}

function getMonitorOwner(monitor: Monitor | undefined) {
  return monitor?.owner ? `${monitor.owner.type}:${monitor.owner.id}` : null;
}

function getDefaultValues(
  monitor: Monitor | undefined,
  selectedProject: Project | null | undefined
): MonitorFormValues {
  if (!monitor) {
    return {
      name: '',
      slug: '',
      project: selectedProject?.slug ?? '',
      owner: null,
      config: {
        scheduleType: ScheduleType.CRONTAB,
        schedule: DEFAULT_CRONTAB,
        timezone: DEFAULT_TIMEZONE,
        scheduleFrequency: DEFAULT_INTERVAL_FREQUENCY,
        scheduleInterval: DEFAULT_INTERVAL_UNIT,
        checkinMargin: null,
        maxRuntime: null,
        failureIssueThreshold: null,
        recoveryThreshold: null,
      },
    };
  }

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

type Props = {
  apiEndpoint: ReturnType<typeof getApiUrl>;
  apiMethod: 'POST' | 'PUT';
  onSubmitSuccess: (monitor: Monitor) => void;
  monitor?: Monitor;
};

export function MonitorForm({monitor, apiEndpoint, apiMethod, onSubmitSuccess}: Props) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {selection} = usePageFilters();

  const selectedProjectId = monitor?.project.id ?? selection.projects[0];
  const selectedProject = selectedProjectId
    ? projects.find(p => p.id === selectedProjectId.toString())
    : null;

  const isSuperuser = isActiveSuperuser();
  const filteredProjects = projects.filter(project => isSuperuser || project.isMember);
  const projectOptions = [
    {key: 'suggested', label: t('Suggested Projects')},
    {key: 'other', label: t('Other Projects')},
  ].map(({key, label}) => ({
    label,
    options: filteredProjects
      .filter(
        project =>
          (platformsWithGuides.includes(project.platform) ? 'suggested' : 'other') === key
      )
      .map(project => ({
        value: project.slug,
        label: project.slug,
        leadingItems: <ProjectAvatar project={project} size={20} />,
      })),
  }));

  // Make sure the saved owner is loaded so the select can show it
  const savedOwner = getMonitorOwner(monitor);
  const ownerCurrentValue = useMemo(
    () => (savedOwner ? [savedOwner] : undefined),
    [savedOwner]
  );
  const {teams, members, fetching, onTeamSearch, onMemberSearch} = useOwners({
    currentValue: ownerCurrentValue,
  });
  const ownerOptions = useOwnerOptions({teams, members, avatarProps: {size: 20}});

  const mutation = useMutation({
    mutationFn: (data: MonitorPayload) =>
      fetchMutation<Monitor>({url: apiEndpoint, method: apiMethod, data}),
    onSuccess: data => onSubmitSuccess(data),
    onError: error => {
      if (error instanceof RequestError) {
        const values = form.state.values;
        const {slug: slugError, ...fieldErrors} = requestErrorToFieldErrors(
          error,
          values
        );
        const handled = setFieldErrors(form, {
          ...fieldErrors,
          // The slug field only shows when editing. A new monitor's slug comes
          // from its name, so show slug errors on the name.
          ...(slugError ? {[monitor ? 'slug' : 'name']: slugError} : {}),
          ...getConfigFieldErrors(error, values),
        });
        if (handled) {
          return;
        }
      }
      toast.error(getRequestErrorUserMessage(error, t('Unable to save monitor.')));
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: getDefaultValues(monitor, selectedProject),
    validators: {onDynamic: schema},
    onSubmit: ({value}) =>
      mutation.mutateAsync(formValuesToPayload(value, !!monitor)).catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <StyledList symbol="colored-numeric">
        {monitor?.isUpserting && (
          <Alert.Container>
            <Alert variant="warning">
              {t(
                'This monitor is managed in code and updates automatically with each check-in. Changes made here may be overwritten!'
              )}
            </Alert>
          </Alert.Container>
        )}

        <StyledListItem>{t('Add a name and project')}</StyledListItem>
        <Container paddingLeft="3xl">
          <Text variant="muted">{t('The name will show up in notifications.')}</Text>
        </Container>
        <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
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
          {monitor && (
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
          )}
          <form.AppField name="project">
            {field => (
              <field.Layout.Stack label={t('Project')} required>
                <field.Base<HTMLInputElement>
                  disabled={
                    monitor
                      ? t('Existing monitors cannot be moved between projects')
                      : undefined
                  }
                >
                  {props => (
                    <Container flex={1} minWidth={0}>
                      <Select
                        id={props.id}
                        name={props.name}
                        aria-invalid={props['aria-invalid']}
                        aria-describedby={props['aria-describedby']}
                        inputRef={props.ref}
                        onBlur={props.onBlur}
                        disabled={props.disabled}
                        placeholder={t('Choose Project')}
                        value={field.state.value || null}
                        onChange={option => field.handleChange(option.value)}
                        options={projectOptions}
                      />
                    </Container>
                  )}
                </field.Base>
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>

        <StyledListItem>{t('Set your schedule')}</StyledListItem>
        <Container paddingLeft="3xl">
          <Text variant="muted">
            {tct('You can use [link:the crontab syntax] or our interval schedule.', {
              link: <ExternalLink href="https://en.wikipedia.org/wiki/Cron" />,
            })}
          </Text>
        </Container>
        <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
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
        </Stack>

        <StyledListItem>{t('Set margins')}</StyledListItem>
        <Container paddingLeft="3xl">
          <Text variant="muted">
            {t('Configure when we mark your monitor as failed or missed.')}
          </Text>
        </Container>
        <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
          <Panel>
            <PanelBody>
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
            </PanelBody>
          </Panel>
        </Stack>

        <StyledListItem>{t('Set thresholds')}</StyledListItem>
        <Container paddingLeft="3xl">
          <Text variant="muted">
            {t('Configure when an issue is created or resolved.')}
          </Text>
        </Container>
        <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
          <Panel>
            <PanelBody>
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
            </PanelBody>
          </Panel>
        </Stack>

        <StyledListItem>{t('Set Owner')}</StyledListItem>
        <Container paddingLeft="3xl">
          <Text variant="muted">
            {t(
              'Choose a team or member as the monitor owner. Issues created will be automatically assigned to the owner.'
            )}
          </Text>
        </Container>
        <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
          <Panel>
            <PanelBody>
              <form.AppField name="owner">
                {field => (
                  <field.Layout.Row
                    label={t('Owner')}
                    hintText={t('Automatically assign issues to a team or user.')}
                  >
                    <field.Base<HTMLInputElement>>
                      {props => (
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
                            onChange={option => field.handleChange(option?.value ?? null)}
                            onInputChange={value => {
                              onMemberSearch(value);
                              onTeamSearch(value);
                            }}
                            isLoading={fetching}
                            options={ownerOptions}
                          />
                        </Container>
                      )}
                    </field.Base>
                  </field.Layout.Row>
                )}
              </form.AppField>
            </PanelBody>
          </Panel>
        </Stack>

        {!!monitor?.config.alert_rule_id && (
          <Fragment>
            <StyledListItem>{t('Notifications')}</StyledListItem>
            <Container paddingLeft="3xl">
              <Text variant="muted">
                {t('Manage notification configuration in Alerts.')}
              </Text>
            </Container>
            <Stack gap="md" paddingLeft="3xl" marginTop="md" marginBottom="3xl">
              <AlertLink
                variant="muted"
                to={makeAlertsPathname({
                  path: `/rules/${monitor.project.slug}/${monitor.config.alert_rule_id}/`,
                  organization,
                })}
              >
                {t('Customize notification configuration in Alerts')}
              </AlertLink>
            </Stack>
          </Fragment>
        )}
      </StyledList>
      <Flex
        justify="end"
        borderTopColor="secondary"
        paddingTop="xl"
        marginTop="2xl"
        marginBottom="xl"
      >
        <form.SubmitButton>{t('Save Changes')}</form.SubmitButton>
      </Flex>
    </form.AppForm>
  );
}

const StyledList = styled(List)`
  width: 800px;
`;

const StyledListItem = styled(ListItem)`
  font-size: ${p => p.theme.font.size.xl};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  line-height: ${p => p.theme.font.lineHeight.default};
`;
