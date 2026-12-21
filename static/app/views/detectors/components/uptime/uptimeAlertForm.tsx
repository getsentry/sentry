import {Fragment, useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {useMutation, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {getDuration} from '@sentry/scraps/duration';
import {
  defaultFormOptions,
  DisplayField,
  setFieldErrors,
  useScrapsForm,
  useStore,
} from '@sentry/scraps/form';
import {Container, Flex, Grid} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {t, tct} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOwnerOptions} from 'sentry/utils/useOwnerOptions';
import {useOwners} from 'sentry/utils/useOwners';
import {useProjects} from 'sentry/utils/useProjects';
import {makeAlertsPathname} from 'sentry/views/alerts/pathnames';
import {GroupedSelect} from 'sentry/views/detectors/components/forms/scraps/common/groupedSelect';
import {UptimeHeadersControl} from 'sentry/views/detectors/components/forms/uptime/detect/uptimeHeadersField';
import {
  readUptimeAssertion,
  UPTIME_DEFAULT_DOWNTIME_THRESHOLD,
  UPTIME_DEFAULT_RECOVERY_THRESHOLD,
  UPTIME_HTTP_METHOD_OPTIONS,
  UPTIME_VALID_INTERVALS_SEC,
  uptimeMethodHasBody,
  uptimeThresholdSchema,
  type UptimeDetectorFormData,
} from 'sentry/views/detectors/components/forms/uptime/fields';

import {
  createEmptyAssertionRoot,
  getNormalizedUptimeAssertion,
  UptimeAssertionsControl,
} from './assertions/field';
import {createMapFormErrors} from './formErrors';
import {HTTPSnippet} from './httpSnippet';
import {PreviewCheckResultProvider, usePreviewCheckResult} from './previewCheckContext';
import {TestUptimeMonitorButton} from './testUptimeMonitorButton';
import type {UptimeRule} from './types';
import {useUptimeAssertionFeatures} from './useUptimeAssertionFeatures';

interface Props {
  handleDelete: () => void;
  rule: UptimeRule;
}

type UptimeAlertFormValues = Pick<
  UptimeDetectorFormData,
  | 'assertion'
  | 'body'
  | 'downtimeThreshold'
  | 'environment'
  | 'headers'
  | 'intervalSeconds'
  | 'method'
  | 'name'
  | 'owner'
  | 'recoveryThreshold'
  | 'timeoutMs'
  | 'traceSampling'
  | 'url'
>;

const METHOD_OPTIONS = UPTIME_HTTP_METHOD_OPTIONS.map(value => ({value, label: value}));
const INTERVAL_OPTIONS = UPTIME_VALID_INTERVALS_SEC.map(value => ({
  value,
  label: t('Every %s', getDuration(value)),
}));

const URL_SCHEMA = z.string().trim().min(1, t('Enter a URL to monitor'));
const NAME_SCHEMA = z.string().trim().min(1, t('Enter a name'));
const ENVIRONMENT_SCHEMA = z.string().min(1, t('Select an environment'));

function getFormValuesFromRule(rule: UptimeRule): UptimeAlertFormValues {
  return {
    name: rule.name,
    environment: rule.environment ?? '',
    url: rule.url,
    method: rule.method,
    body: rule.body ?? '',
    headers: rule.headers,
    intervalSeconds: rule.intervalSeconds,
    timeoutMs: rule.timeoutMs,
    traceSampling: rule.traceSampling,
    owner: rule.owner ? `${rule.owner.type}:${rule.owner.id}` : '',
    recoveryThreshold: rule.recoveryThreshold,
    downtimeThreshold: rule.downtimeThreshold,
    // Empty children signals "edit with no assertions" rather than defaults.
    assertion: rule.assertion ?? {root: createEmptyAssertionRoot()},
  };
}

function getRequestData(values: UptimeAlertFormValues) {
  return {
    url: values.url,
    method: values.method,
    headers: values.headers,
    body: uptimeMethodHasBody(values.method) ? values.body : null,
    timeoutMs: values.timeoutMs,
    assertion: getNormalizedUptimeAssertion(readUptimeAssertion(values.assertion)),
  };
}

function getUpdatePayload(values: UptimeAlertFormValues) {
  return {
    ...getRequestData(values),
    name: values.name,
    environment: values.environment,
    intervalSeconds: values.intervalSeconds,
    traceSampling: values.traceSampling,
    owner: values.owner || null,
    downtimeThreshold: values.downtimeThreshold ?? UPTIME_DEFAULT_DOWNTIME_THRESHOLD,
    recoveryThreshold: values.recoveryThreshold ?? UPTIME_DEFAULT_RECOVERY_THRESHOLD,
  };
}

export function UptimeAlertForm({handleDelete, rule}: Props) {
  return (
    <PreviewCheckResultProvider>
      <UptimeAlertFormContent handleDelete={handleDelete} rule={rule} />
    </PreviewCheckResultProvider>
  );
}

function UptimeAlertFormContent({handleDelete, rule}: Props) {
  const navigate = useNavigate();
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {projects} = useProjects();
  const {hasRuntimeAssertions} = useUptimeAssertionFeatures();
  const previewCheckResult = usePreviewCheckResult();

  const project = projects.find(p => p.slug === rule.projectSlug);
  const rulePath = {
    organizationIdOrSlug: organization.slug,
    projectIdOrSlug: rule.projectSlug,
    uptimeDetectorId: rule.id,
  };

  const mutation = useMutation({
    mutationFn: (data: ReturnType<typeof getUpdatePayload>) =>
      fetchMutation<UptimeRule>({
        url: getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/uptime/$uptimeDetectorId/',
          {path: rulePath}
        ),
        method: 'PUT',
        data,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/uptime/$uptimeDetectorId/',
          {path: rulePath}
        )
      );
      navigate(
        makeAlertsPathname({
          path: `/rules/uptime/${rule.projectSlug}/${rule.id}/details/`,
          organization,
        })
      );
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: getFormValuesFromRule(rule),
    onSubmit: async ({value, formApi}) => {
      try {
        await mutation.mutateAsync(getUpdatePayload(value));
      } catch (error) {
        if (error instanceof RequestError) {
          const mapped = createMapFormErrors(previewCheckResult)(error.responseJSON);
          const nonFieldError = mapped?.nonFieldErrors?.[0];
          if (nonFieldError) {
            toast.error(nonFieldError);
            return;
          }
          if (
            setFieldErrors(
              formApi,
              requestErrorToFieldErrors(error, formApi.state.values)
            )
          ) {
            return;
          }
        }
        toast.error(t('Unable to save uptime rule'));
      }
    },
  });

  const method = useStore(form.store, state => state.values.method);
  const intervalSeconds = useStore(form.store, state => state.values.intervalSeconds);
  const environment = useStore(form.store, state => state.values.environment);
  const owner = useStore(form.store, state => state.values.owner);
  const showBody = uptimeMethodHasBody(method);

  const [newEnvironment, setNewEnvironment] = useState<string>();
  const environments = new Set(project?.environments);
  for (const value of [newEnvironment, environment]) {
    if (value) {
      environments.add(value);
    }
  }
  const environmentOptions = Array.from(environments, value => ({value, label: value}));

  const ownerCurrentValue = useMemo(() => (owner ? [owner] : undefined), [owner]);
  const {teams, members, fetching, onTeamSearch, onMemberSearch} = useOwners({
    currentValue: ownerCurrentValue,
  });
  const ownerOptions = useOwnerOptions({
    teams,
    members,
    avatarProps: {size: 20},
    memberOfProjectSlugs: [rule.projectSlug],
  });

  return (
    <form.AppForm form={form}>
      <List symbol="colored-numeric">
        <FormStep
          title={t('Select a project and environment')}
          description={t(
            'The selected project and environment is where Uptime Issues will be created.'
          )}
        >
          <Grid columns="repeat(auto-fit, minmax(150px, 1fr))" gap="xl" align="start">
            <DisplayField.Stack
              label={t('Project')}
              hintText={t('Existing uptime rules cannot be moved between projects')}
              variant="compact"
            >
              <Text>{rule.projectSlug}</Text>
            </DisplayField.Stack>
            <form.AppField
              name="environment"
              validators={{onDynamic: ENVIRONMENT_SCHEMA}}
            >
              {field => (
                <field.Layout.Stack label={t('Environment')} required>
                  <field.Select<string | null>
                    placeholder={t('Select an environment')}
                    noOptionsMessage={() => t('Start typing to create an environment')}
                    options={environmentOptions}
                    value={field.state.value || null}
                    creatable
                    onCreateOption={value => {
                      setNewEnvironment(value);
                      field.handleChange(value);
                    }}
                    onChange={value => field.handleChange(value ?? '')}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          </Grid>
        </FormStep>

        <FormStep
          title={t('Configure Request')}
          description={t('Configure the HTTP request made for uptime checks.')}
        >
          <form.FieldGroup>
            <form.AppField name="url" validators={{onDynamic: URL_SCHEMA}}>
              {field => (
                <field.Layout.Row label={t('URL')} required>
                  <field.Input
                    placeholder={t('The URL to monitor')}
                    value={field.state.value}
                    onChange={field.handleChange}
                    monospace
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
            <form.AppField name="method">
              {field => (
                <field.Layout.Row label={t('Method')} required>
                  <field.Select<string>
                    options={METHOD_OPTIONS}
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
            <form.AppField name="intervalSeconds">
              {field => (
                <field.Layout.Row
                  label={t('Interval')}
                  variant="compact"
                  required
                  hintText={tct(
                    'The amount of time between each uptime check request. Selecting a period of [interval] means it will take at least [expectedFailureInterval] until you are notified of a failure. [link:Learn more].',
                    {
                      link: (
                        <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/#uptime-check-failures" />
                      ),
                      interval: <strong>{getDuration(intervalSeconds)}</strong>,
                      expectedFailureInterval: (
                        <strong>{getDuration(intervalSeconds * 3)}</strong>
                      ),
                    }
                  )}
                >
                  <field.Select
                    options={INTERVAL_OPTIONS}
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
            <form.AppField name="timeoutMs">
              {field => (
                <field.Layout.Row label={t('Timeout')} required>
                  <field.Range
                    min={1}
                    max={60}
                    step={0.25}
                    ticks={{values: [1, 10, 20, 30, 40, 50, 60], labels: true}}
                    formatOptions={{
                      style: 'unit',
                      unit: 'second',
                      unitDisplay: 'narrow',
                      maximumFractionDigits: 2,
                    }}
                    value={field.state.value / 1000}
                    onChange={seconds => field.handleChange(seconds * 1000)}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
            <form.AppField name="headers">
              {field => (
                <field.Layout.Row
                  label={t('Headers')}
                  variant="compact"
                  hintText={t(
                    'Avoid adding sensitive credentials to headers as they are stored in plain text.'
                  )}
                >
                  <field.Base<HTMLInputElement>>
                    {fieldProps => (
                      <UptimeHeadersControl
                        fieldProps={fieldProps}
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    )}
                  </field.Base>
                </field.Layout.Row>
              )}
            </form.AppField>
            {showBody && (
              <form.AppField name="body">
                {field => (
                  <field.Layout.Row label={t('Body')}>
                    <field.TextArea
                      rows={4}
                      maxRows={15}
                      autosize
                      monospace
                      placeholder='{"key": "value"}'
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Row>
                )}
              </form.AppField>
            )}
            <form.AppField name="traceSampling">
              {field => (
                <field.Layout.Row
                  label={t('Allow Sampling')}
                  variant="compact"
                  hintText={tct(
                    'Defer the sampling decision to a Sentry SDK configured in your application. Disable to prevent all span sampling. [link:Learn more].',
                    {
                      link: (
                        <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/uptime-tracing/" />
                      ),
                    }
                  )}
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
          </form.FieldGroup>
          <Alert.Container>
            <Alert variant="muted">
              {tct(
                'By enabling uptime monitoring, you acknowledge that uptime check data may be stored outside your selected data region. [link:Learn more].',
                {
                  link: (
                    <ExternalLink href="https://docs.sentry.io/organization/data-storage-location/#data-stored-in-us" />
                  ),
                }
              )}
            </Alert>
          </Alert.Container>
          <form.Subscribe selector={state => state.values}>
            {values => (
              <HTTPSnippet
                url={values.url}
                method={values.method}
                headers={values.headers}
                body={uptimeMethodHasBody(values.method) ? values.body : null}
                traceSampling={values.traceSampling}
              />
            )}
          </form.Subscribe>
        </FormStep>

        {hasRuntimeAssertions && (
          <FormStep
            title={t('Verification')}
            description={t(
              'Define conditions that must be met for the check to be considered successful.'
            )}
          >
            <form.FieldGroup>
              <form.AppField name="assertion">
                {field => (
                  <field.Layout.Stack label={t('Assertions')}>
                    <field.Base<HTMLDivElement>>
                      {fieldProps => (
                        <Container
                          {...fieldProps}
                          role="group"
                          aria-label={t('Assertions')}
                          tabIndex={-1}
                          width="100%"
                        >
                          <UptimeAssertionsControl
                            value={readUptimeAssertion(field.state.value)}
                            onChange={field.handleChange}
                          />
                        </Container>
                      )}
                    </field.Base>
                  </field.Layout.Stack>
                )}
              </form.AppField>
            </form.FieldGroup>
          </FormStep>
        )}

        <FormStep
          title={t('Set thresholds')}
          description={t('Configure when an issue is created or resolved.')}
        >
          <form.FieldGroup>
            <form.AppField
              name="downtimeThreshold"
              validators={{onDynamic: uptimeThresholdSchema}}
            >
              {field => {
                const threshold = field.state.value || UPTIME_DEFAULT_DOWNTIME_THRESHOLD;
                return (
                  <field.Layout.Row
                    label={t('Failure Tolerance')}
                    hintText={tct(
                      'Issue created after [threshold] consecutive failures (after [downtime] of downtime).',
                      {
                        threshold: <strong>{threshold}</strong>,
                        downtime: (
                          <strong>{getDuration(intervalSeconds * threshold)}</strong>
                        ),
                      }
                    )}
                  >
                    <field.Number
                      min={1}
                      placeholder={t('Defaults to %s', UPTIME_DEFAULT_DOWNTIME_THRESHOLD)}
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Row>
                );
              }}
            </form.AppField>
            <form.AppField
              name="recoveryThreshold"
              validators={{onDynamic: uptimeThresholdSchema}}
            >
              {field => {
                const threshold = field.state.value || UPTIME_DEFAULT_RECOVERY_THRESHOLD;
                return (
                  <field.Layout.Row
                    label={t('Recovery Tolerance')}
                    hintText={tct(
                      'Issue resolved after [threshold] consecutive successes (after [uptime] of recovered uptime).',
                      {
                        threshold: <strong>{threshold}</strong>,
                        uptime: (
                          <strong>{getDuration(intervalSeconds * threshold)}</strong>
                        ),
                      }
                    )}
                  >
                    <field.Number
                      min={1}
                      placeholder={t('Defaults to %s', UPTIME_DEFAULT_RECOVERY_THRESHOLD)}
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Row>
                );
              }}
            </form.AppField>
          </form.FieldGroup>
        </FormStep>

        <FormStep
          title={t('Establish ownership')}
          description={t(
            'Choose a team or member as the rule owner. Issues created will be automatically assigned to the owner.'
          )}
        >
          <Grid columns="repeat(auto-fit, minmax(150px, 1fr))" gap="xl" align="start">
            <form.AppField name="name" validators={{onDynamic: NAME_SCHEMA}}>
              {field => (
                <field.Layout.Stack label={t('Uptime rule name')} required>
                  <field.Input
                    placeholder={t('Uptime rule name')}
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
            <form.AppField name="owner">
              {field => (
                <field.Layout.Stack label={t('Owner')}>
                  <field.Base<HTMLInputElement>>
                    {(fieldProps, {indicator}) => (
                      <GroupedSelect
                        {...fieldProps}
                        indicator={indicator}
                        placeholder={t('Select a member or team')}
                        clearable
                        isLoading={fetching}
                        options={ownerOptions}
                        value={field.state.value || null}
                        onChange={value => field.handleChange(value ?? '')}
                        onInputChange={value => {
                          onMemberSearch(value);
                          onTeamSearch(value);
                        }}
                      />
                    )}
                  </field.Base>
                </field.Layout.Stack>
              )}
            </form.AppField>
          </Grid>
        </FormStep>
      </List>

      <Flex justify="between" gap="md">
        <Flex gap="md">
          <Confirm
            message={t(
              'Are you sure you want to delete "%s"? Once deleted, this alert cannot be recreated automatically.',
              rule.name
            )}
            title={t('Delete Uptime Rule?')}
            priority="danger"
            confirmText={t('Delete Rule')}
            onConfirm={handleDelete}
          >
            <Button variant="danger">{t('Delete Rule')}</Button>
          </Confirm>
          {hasRuntimeAssertions && (
            <TestUptimeMonitorButton
              label={t('Test Rule')}
              getFormData={() => getRequestData(form.state.values)}
            />
          )}
        </Flex>
        <form.SubmitButton>{t('Save Rule')}</form.SubmitButton>
      </Flex>
    </form.AppForm>
  );
}

const AlertListItem = styled(ListItem)`
  font-size: ${p => p.theme.font.size.xl};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  line-height: 1.3;
`;

function FormStep({
  title,
  description,
  children,
}: {
  children: React.ReactNode;
  description: React.ReactNode;
  title: React.ReactNode;
}) {
  return (
    <Fragment>
      <AlertListItem>{title}</AlertListItem>
      <Container paddingLeft="3xl">
        <Text variant="muted">{description}</Text>
      </Container>
      <Container margin="md 0 3xl 3xl">{children}</Container>
    </Fragment>
  );
}
