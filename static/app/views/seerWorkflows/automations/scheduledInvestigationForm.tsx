import {useEffect, useImperativeHandle} from 'react';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Disclosure} from '@sentry/scraps/disclosure';
import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  useStore,
} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {timezoneOptions} from 'sentry/data/timezones';
import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {STRATEGY_META} from 'sentry/views/seerWorkflows/strategies';
import type {
  SeerWorkflowConfigResponse,
  WorkflowCronSchedule,
} from 'sentry/views/seerWorkflows/types';
import {
  getAutomationDetailPath,
  getAutomationsPath,
} from 'sentry/views/seerWorkflows/utils';

import {useCreateConfig, useUpdateConfig} from './hooks/configs';
import {
  FormSection,
  type CreateAutomationFormProps,
  type EditAutomationFormProps,
} from './baseForm';
import {ISSUE_TRIGGER_LABELS, ISSUE_TRIGGERS} from './issueTriggers';
import {isValidCrontab, ScheduleField, ScheduleSummary} from './scheduleField';
import {
  DEFAULT_AUTOMATION_SERVICE_ACCOUNT_SCOPES,
  getServiceAccountProjectIds,
  getServiceAccountProjectSelection,
  ProjectSelector,
  ServiceAccountPermissions,
  ServiceAccountSummary,
  useHasAllProjectsAccess,
  type ProjectSelection,
} from './serviceAccountAccess';
import {
  getSlackChannelChange,
  getSlackChannelDraft,
  slackChannelSchema,
} from './slackChannel';
import {SlackNotificationsField} from './slackNotificationsField';

/**
 * The most schedules one automation can run on. The backend supports storing
 * multiple crons but we simplify to 1 cron per config for now.
 */
const MAX_SCHEDULES = 1;

// Matches the backend's limit
const MAX_PROMPT_LENGTH = 4096;

const schema = z.object({
  name: z.string().trim().min(1, t('Give your automation a name.')).max(64),
  enabled: z.boolean(),
  startsOn: z.enum(['schedule', 'issue_event']),
  issueTriggers: z.array(z.enum(ISSUE_TRIGGERS)),
  crontabs: z
    .array(
      z
        .string()
        .trim()
        .max(64, t('A crontab schedule can be at most 64 characters.'))
        .refine(isValidCrontab, {
          message: t('Enter a valid crontab schedule, e.g. 0 0 * * *'),
        })
    )
    .min(1)
    .max(MAX_SCHEDULES),
  /**
   * IANA name that every schedule is evaluated in
   */
  timezone: z.string(),
  projects: z
    .object({allProjects: z.boolean(), projectIds: z.array(z.string())})
    .refine(projects => projects.allProjects || projects.projectIds.length > 0, {
      message: t('Choose at least one project.'),
    }),
  /**
   * Empty means all environments
   */
  environment: z.string(),
  serviceAccountProjects: z.object({
    allProjects: z.boolean(),
    projectIds: z.array(z.string()),
  }),
  scopes: z
    .array(z.string())
    .min(1, t('Give the service account at least one permission.')),
  prompt: z
    .string()
    .trim()
    .max(
      MAX_PROMPT_LENGTH,
      t('A prompt can be at most %s characters.', MAX_PROMPT_LENGTH)
    ),
  slackChannel: slackChannelSchema,
});

/**
 * Every day at midnight
 */
const DEFAULT_CRONTAB = '0 0 * * *';

const DEFAULT_TIMEZONE = 'UTC';

/**
 * The form's schedule fields for an automation's saved schedules. The form has one
 * timezone for every crontab, so it uses the first schedule's. Returns undefined
 * when there are no saved schedules.
 */
function getSavedSchedule(cronSchedules: WorkflowCronSchedule[] | null) {
  const [first] = cronSchedules ?? [];
  if (!cronSchedules || !first) {
    return;
  }
  return {
    crontabs: cronSchedules.slice(0, MAX_SCHEDULES).map(schedule => schedule.crontab),
    timezone: first.timezone,
  };
}

const ENVIRONMENTS = ['production', 'staging', 'development'];

/**
 * Select value for all environments, since the select shows an empty value as unset
 */
const ALL_ENVIRONMENTS = '__all__';

type CreateScheduledAutomationFormProps = CreateAutomationFormProps & {
  kind: 'custom' | 'agentic_triage';
};

export function ScheduledInvestigationForm(
  props: CreateScheduledAutomationFormProps | EditAutomationFormProps
) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const serviceAccount = props.mode === 'edit' ? props.config.serviceAccount : null;
  const savedSlackDestination =
    props.mode === 'edit' ? (props.config.slackChannel ?? null) : null;
  const grantableScopes = new Set<string>(organization.access);
  const readOnly = props.mode === 'edit' && props.readOnly;
  const savedPrompt = props.mode === 'edit' ? getSavedPrompt(props.config) : '';
  const isCustom =
    props.mode === 'create'
      ? props.kind === 'custom'
      : 'prompt' in props.config.actionSettings;
  const canStartOnIssueEvents =
    props.mode === 'create' &&
    isCustom &&
    organization.features.includes('seer-issue-event-automations');
  const hasAllProjectsAccess = useHasAllProjectsAccess();
  const {projects} = useProjects();
  const firstProject = projects
    .filter(project => project.hasAccess)
    .sort((a, b) => a.slug.localeCompare(b.slug))[0];

  // All projects when the user can grant them, otherwise their first project
  const defaultProjects: ProjectSelection =
    props.mode === 'edit'
      ? getProjectSelection(props.config.projects)
      : {
          allProjects: hasAllProjectsAccess,
          projectIds: !hasAllProjectsAccess && firstProject ? [firstProject.id] : [],
        };

  const savedStartsOn: z.infer<typeof schema>['startsOn'] =
    props.mode === 'edit' && props.config.strategy === 'issue_event_investigation'
      ? 'issue_event'
      : 'schedule';
  const savedIssueTriggers: Array<z.infer<typeof schema>['issueTriggers'][number]> =
    props.mode === 'edit' ? (props.config.triggers ?? []) : ['issue.created'];

  // Nothing is saved yet when creating
  const savedSchedule =
    props.mode === 'edit' ? getSavedSchedule(props.config.cronSchedules) : undefined;

  // Keeps a saved environment outside the presets selectable
  const currEnvironment =
    props.mode === 'edit' ? (props.config.environments[0] ?? '') : '';
  const environmentOptions =
    !currEnvironment || ENVIRONMENTS.includes(currEnvironment)
      ? ENVIRONMENTS
      : [...ENVIRONMENTS, currEnvironment];

  // Mutations
  const createConfig = useCreateConfig();
  const updateConfig = useUpdateConfig({
    configId: props.mode === 'edit' ? props.config.id : '',
  });
  const mutationError = props.mode === 'create' ? createConfig.error : updateConfig.error;
  const saveConfig = async (
    value: z.infer<typeof schema>
  ): Promise<SeerWorkflowConfigResponse> => {
    const fields = {
      slackChannel: form.getFieldMeta('slackChannel')?.isDirty
        ? getSlackChannelChange(
            value.slackChannel,
            form.options.defaultValues?.slackChannel ?? null
          )
        : undefined,
      cronSchedules: value.crontabs.map(crontab => ({crontab, timezone: value.timezone})),
      projectIds: value.projects.allProjects
        ? [ALL_ACCESS_PROJECTS]
        : value.projects.projectIds.map(Number),
      serviceAccount: {
        scopes: value.scopes,
        // An automation scoped to all projects needs a service account that reaches them
        projectIds: getServiceAccountProjectIds(
          value.serviceAccountProjects,
          value.projects
        ).map(Number),
        allProjects:
          value.projects.allProjects || value.serviceAccountProjects.allProjects,
      },
    };
    const {cronSchedules, ...sharedFields} = fields;
    const environments = value.environment ? [value.environment] : [];
    if (props.mode === 'create') {
      const config = await createConfig.mutateAsync(
        value.startsOn === 'issue_event'
          ? {
              ...sharedFields,
              actionSettings: {prompt: value.prompt},
              triggers: value.issueTriggers,
              enabled: value.enabled,
              strategy: 'issue_event_investigation',
              name: value.name,
            }
          : {
              ...fields,
              actionSettings: isCustom
                ? {prompt: value.prompt}
                : {skill: 'agentic_triage'},
              environments,
              enabled: value.enabled,
              strategy: 'scheduled_investigation',
              name: value.name,
            }
      );
      toast.success(t('Automation created.'));
      navigate(getAutomationDetailPath(organization.slug, config.id));
      return config;
    }
    const config = await updateConfig.mutateAsync({
      ...(value.startsOn === 'issue_event'
        ? {...sharedFields, triggers: value.issueTriggers}
        : {...fields, environments}),
      ...(isCustom ? {actionSettings: {prompt: value.prompt}} : {}),
      name: props.name,
    });
    toast.success(t('Automation saved.'));
    props.onSaved();
    return config;
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    ...(props.mode === 'edit' ? {formId: props.formId} : {}),
    defaultValues: {
      enabled: props.mode === 'edit' ? props.config.enabled : false,
      name:
        props.mode === 'create'
          ? isCustom
            ? t('Custom automation')
            : t('Agentic Triage')
          : (props.config.name ?? STRATEGY_META.scheduled_investigation.label),
      startsOn: savedStartsOn,
      issueTriggers: savedIssueTriggers,
      crontabs: savedSchedule?.crontabs ?? [DEFAULT_CRONTAB],
      timezone: savedSchedule?.timezone ?? DEFAULT_TIMEZONE,
      projects: defaultProjects,
      environment: currEnvironment,
      prompt: savedPrompt,
      serviceAccountProjects: getServiceAccountProjectSelection(serviceAccount),
      scopes:
        serviceAccount?.scopes ??
        DEFAULT_AUTOMATION_SERVICE_ACCOUNT_SCOPES.filter(scope =>
          grantableScopes.has(scope)
        ),
      slackChannel: getSlackChannelDraft(savedSlackDestination),
    },
    validators: {onDynamic: schema},
    onSubmit: async ({value, formApi}) => {
      if (isCustom && !value.prompt.trim()) {
        setFieldErrors(formApi, {
          prompt: {message: t('Write a prompt for Seer to run.')},
        });
        return;
      }
      if (value.startsOn === 'issue_event') {
        if (value.issueTriggers.length === 0) {
          setFieldErrors(formApi, {
            issueTriggers: {message: t('Choose at least one trigger.')},
          });
          return;
        }
        // Issue events can't cover every project until all-project detectors roll out
        if (value.projects.allProjects) {
          setFieldErrors(formApi, {
            projects: {message: t('Choose the projects whose issues start a run.')},
          });
          return;
        }
      }
      try {
        const config = await saveConfig(schema.parse(value));
        if (props.mode === 'edit') {
          formApi.reset({
            name: value.name,
            enabled: config.enabled,
            startsOn: value.startsOn,
            issueTriggers: config.triggers ?? value.issueTriggers,
            // Shows the schedules as they were saved
            crontabs: getSavedSchedule(config.cronSchedules)?.crontabs ?? value.crontabs,
            timezone: getSavedSchedule(config.cronSchedules)?.timezone ?? value.timezone,
            projects: getProjectSelection(config.projects),
            environment: config.environments[0] ?? '',
            prompt: getSavedPrompt(config),
            serviceAccountProjects: getServiceAccountProjectSelection(
              config.serviceAccount
            ),
            scopes: config.serviceAccount?.scopes ?? value.scopes,
            slackChannel: getSlackChannelDraft(config.slackChannel),
          });
        }
      } catch (error) {
        toast.error(getRequestErrorUserMessage(error, t('Unable to save automation.')));
        if (error instanceof RequestError) {
          setFieldErrors(formApi, requestErrorToFieldErrors(error, formApi.state.values));
        }
      }
    },
  });
  const formRef = props.mode === 'edit' ? props.formRef : undefined;
  // Lets the page header's Cancel button discard changes from outside the form
  useImperativeHandle(formRef, () => ({reset: () => form.reset()}), [form]);
  const hasChanges = useStore(form.store, state => !state.isDefaultValue);
  const setFormHasChanges = props.mode === 'edit' ? props.setFormHasChanges : undefined;
  useEffect(() => setFormHasChanges?.(hasChanges), [setFormHasChanges, hasChanges]);

  const serviceAccountProjects = useStore(
    form.store,
    state => state.values.serviceAccountProjects
  );
  const scopes = useStore(form.store, state => state.values.scopes);
  const crontabs = useStore(form.store, state => state.values.crontabs);
  const startsOn = useStore(form.store, state => state.values.startsOn);
  // Projects in the automation's scope are always granted to its service account
  const scopeProjects = useStore(form.store, state => state.values.projects);
  const scopeProjectIds = scopeProjects.allProjects ? [] : scopeProjects.projectIds;

  return (
    <Container maxWidth="960px" width="100%" containerType="inline-size">
      <form.AppForm form={form}>
        <Stack gap="lg">
          {mutationError && (
            <Alert variant="danger">
              {getRequestErrorUserMessage(mutationError, t('Unable to save automation.'))}
            </Alert>
          )}
          <FormSection title={t('Description')}>
            <form.FieldGroup>
              {props.mode === 'create' && (
                <form.AppField name="name">
                  {field => (
                    <field.Layout.Stack label={t('Name')} required>
                      <field.Input
                        value={field.state.value}
                        onChange={field.handleChange}
                        placeholder={t('e.g. Investigate checkout errors')}
                        maxLength={64}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )}
              {props.mode === 'edit' && (
                <Container padding="lg xl">
                  <Text variant="muted">
                    {
                      STRATEGY_META[
                        startsOn === 'issue_event'
                          ? 'issue_event_investigation'
                          : 'scheduled_investigation'
                      ].description
                    }
                  </Text>
                </Container>
              )}
            </form.FieldGroup>
          </FormSection>

          <FormSection title={t('Trigger')}>
            <form.FieldGroup>
              {canStartOnIssueEvents && (
                <form.AppField name="startsOn">
                  {field => (
                    <field.Layout.Row label={t('Starts')}>
                      <Flex justify="end">
                        <Container>
                          <field.CompactSelect
                            value={field.state.value}
                            onChange={value => {
                              // A hidden invalid schedule would block submitting
                              form.resetField('crontabs');
                              field.handleChange(value);
                            }}
                            options={[
                              {value: 'schedule' as const, label: t('On a schedule')},
                              {value: 'issue_event' as const, label: t('On a trigger')},
                            ]}
                          />
                        </Container>
                      </Flex>
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {startsOn === 'issue_event' ? (
                <form.AppField name="issueTriggers">
                  {field => (
                    <field.Layout.Row
                      label={t('Triggers')}
                      hintText={t('Seer runs once for each issue a trigger happens to.')}
                      required
                    >
                      <field.Select
                        multiple
                        value={field.state.value}
                        onChange={field.handleChange}
                        disabled={readOnly}
                        options={ISSUE_TRIGGERS.map(trigger => ({
                          value: trigger,
                          label: ISSUE_TRIGGER_LABELS[trigger],
                        }))}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              ) : (
                <form.AppField name="crontabs" mode="array">
                  {field => (
                    <Flex
                      direction={{zero: 'column', md: 'row'}}
                      align={{zero: 'stretch', md: 'start'}}
                      justify="between"
                      gap={{zero: 'md', md: 'xl'}}
                    >
                      <Stack gap="xs" width={{zero: '100%', md: '50%'}}>
                        <field.Meta.Label>{t('Schedule')}</field.Meta.Label>
                        <field.Meta.HintText>
                          {t('How often Seer runs this automation.')}
                        </field.Meta.HintText>
                      </Stack>
                      <Stack gap="md" flexGrow={1}>
                        {field.state.value.map((_, index) => (
                          <form.AppField key={index} name={`crontabs[${index}]`}>
                            {crontabField => (
                              <crontabField.Base<HTMLInputElement>>
                                {({disabled: _disabled, ...inputProps}) => (
                                  <ScheduleField
                                    // Leaving edit mode can reset the crontab under the picker
                                    key={String(readOnly)}
                                    value={crontabField.state.value}
                                    onChange={crontabField.handleChange}
                                    disabled={readOnly}
                                    inputProps={inputProps}
                                  />
                                )}
                              </crontabField.Base>
                            )}
                          </form.AppField>
                        ))}
                        <form.AppField name="timezone">
                          {timezoneField => (
                            <timezoneField.Base>
                              {() => (
                                <Stack width="100%">
                                  <Select
                                    aria-label={t('Timezone')}
                                    value={timezoneField.state.value}
                                    options={timezoneOptions}
                                    disabled={readOnly}
                                    onChange={option =>
                                      timezoneField.handleChange(option.value)
                                    }
                                  />
                                </Stack>
                              )}
                            </timezoneField.Base>
                          )}
                        </form.AppField>
                        {crontabs.map((crontab, index) => (
                          <ScheduleSummary key={index} crontab={crontab} />
                        ))}
                      </Stack>
                    </Flex>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          </FormSection>

          <FormSection title={t('Scope')}>
            <form.FieldGroup>
              <form.AppField name="projects">
                {field => (
                  <field.Layout.Stack
                    label={t('Projects')}
                    hintText={t('Seer investigates issues in these projects.')}
                  >
                    <field.Base>
                      {() => (
                        <ProjectSelector
                          value={field.state.value}
                          showReason={false}
                          disabled={readOnly}
                          onChange={next => {
                            // A project leaves the grant when it leaves the scope
                            const dropped = new Set(
                              scopeProjectIds.filter(
                                id => next.allProjects || !next.projectIds.includes(id)
                              )
                            );
                            if (dropped.size > 0) {
                              form.setFieldValue('serviceAccountProjects', {
                                ...serviceAccountProjects,
                                projectIds: serviceAccountProjects.projectIds.filter(
                                  id => !dropped.has(id)
                                ),
                              });
                            }
                            field.handleChange(next);
                          }}
                          emptyMessage={
                            firstProject
                              ? t('Add projects for this automation to investigate.')
                              : t('You do not have access to any projects.')
                          }
                        />
                      )}
                    </field.Base>
                  </field.Layout.Stack>
                )}
              </form.AppField>
              {startsOn === 'schedule' && (
                <form.AppField name="environment">
                  {field => (
                    <field.Layout.Row label={t('Environments')}>
                      <field.Select
                        value={field.state.value || ALL_ENVIRONMENTS}
                        onChange={value =>
                          field.handleChange(value === ALL_ENVIRONMENTS ? '' : value)
                        }
                        disabled={readOnly}
                        options={[
                          {value: ALL_ENVIRONMENTS, label: t('All environments')},
                          ...environmentOptions.map(environment => ({
                            value: environment,
                            label: environment,
                          })),
                        ]}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          </FormSection>

          <FormSection title={t('Actions')}>
            <form.FieldGroup>
              {isCustom && (
                <form.AppField name="prompt">
                  {field => (
                    <field.Layout.Stack
                      label={t('Prompt')}
                      required
                      hintText={t(
                        'What Seer does on each run, as the service account below.'
                      )}
                    >
                      <field.TextArea
                        value={field.state.value}
                        onChange={field.handleChange}
                        placeholder={t(
                          'e.g. Summarize the new errors in checkout since the last run and call out any that started after a release.'
                        )}
                        rows={5}
                        maxLength={MAX_PROMPT_LENGTH}
                        disabled={readOnly}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )}
              <SlackNotificationsField
                form={form}
                fields={{slackChannel: 'slackChannel'}}
                readOnly={readOnly}
                savedDestination={savedSlackDestination}
                hintText={t('Announce each run in a new Slack thread.')}
              />
            </form.FieldGroup>
          </FormSection>

          <FormSection title={t('Service account')}>
            <form.FieldGroup>
              <Stack gap="lg">
                <Text variant="muted">
                  {t(
                    'Investigations run as a service account that belongs to this automation. It can only reach the projects and permissions it is given.'
                  )}
                </Text>
                <Disclosure>
                  <Disclosure.Title>
                    <ServiceAccountSummary
                      access={serviceAccountProjects}
                      scopeProjects={scopeProjects}
                      scopes={scopes}
                    />
                  </Disclosure.Title>
                  <Disclosure.Content>
                    <Stack gap="2xl" paddingTop="md">
                      <form.AppField name="serviceAccountProjects">
                        {field => (
                          <field.Layout.Stack label={t('Project access')}>
                            <field.Base>
                              {() => (
                                <Stack gap="lg" width="100%">
                                  <Text size="sm" variant="muted">
                                    {t(
                                      'Projects in the automation scope are always included. Add any others an investigation should look into, like upstream services.'
                                    )}
                                  </Text>
                                  <ProjectSelector
                                    value={field.state.value}
                                    scopeProjects={scopeProjects}
                                    disabled={readOnly}
                                    onChange={field.handleChange}
                                    emptyMessage={t(
                                      'Add a project to give the service account access.'
                                    )}
                                  />
                                </Stack>
                              )}
                            </field.Base>
                          </field.Layout.Stack>
                        )}
                      </form.AppField>
                      <Container borderTopColor="primary" paddingTop="2xl">
                        <form.AppField name="scopes">
                          {field => (
                            <field.Layout.Stack label={t('Permissions')}>
                              <field.Base>
                                {() => (
                                  <Stack gap="lg" width="100%">
                                    <Text size="sm" variant="muted">
                                      {t(
                                        'Read access is enough to investigate. Grant write access only for the actions you want this automation to take.'
                                      )}
                                    </Text>
                                    <ServiceAccountPermissions
                                      value={field.state.value}
                                      disabled={readOnly}
                                      onChange={field.handleChange}
                                    />
                                  </Stack>
                                )}
                              </field.Base>
                            </field.Layout.Stack>
                          )}
                        </form.AppField>
                      </Container>
                    </Stack>
                  </Disclosure.Content>
                </Disclosure>
              </Stack>
            </form.FieldGroup>
          </FormSection>

          <Flex align="center" justify="between" gap="lg" wrap="wrap">
            <Text variant="muted" size="sm">
              {t('Changes apply when you save.')}
            </Text>
            {props.mode === 'create' && (
              <Flex gap="md">
                <LinkButton to={getAutomationsPath(organization.slug)}>
                  {t('Cancel')}
                </LinkButton>
                <form.SubmitButton variant="primary">
                  {t('Create automation')}
                </form.SubmitButton>
              </Flex>
            )}
          </Flex>
        </Stack>
      </form.AppForm>
    </Container>
  );
}

function getSavedPrompt({actionSettings}: SeerWorkflowConfigResponse): string {
  return 'prompt' in actionSettings ? actionSettings.prompt : '';
}

function getProjectSelection(projectIds: number[]): ProjectSelection {
  const allProjects = projectIds.includes(ALL_ACCESS_PROJECTS);
  return {allProjects, projectIds: allProjects ? [] : projectIds.map(String)};
}
