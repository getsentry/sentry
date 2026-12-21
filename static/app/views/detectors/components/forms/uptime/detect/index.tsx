import {z} from 'zod';

import {getDuration} from '@sentry/scraps/duration';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t, tct} from 'sentry/locale';
import {
  UPTIME_DEFAULT_DOWNTIME_THRESHOLD,
  UPTIME_HTTP_METHOD_OPTIONS,
  UPTIME_VALID_INTERVALS_SEC,
  useUptimeDetectorForm,
  useUptimeDetectorFormField,
  uptimeMethodHasBody,
  uptimeThresholdSchema,
} from 'sentry/views/detectors/components/forms/uptime/fields';
import {HTTPSnippet} from 'sentry/views/detectors/components/uptime/httpSnippet';

import {UptimeHeadersControl} from './uptimeHeadersField';

const INTERVAL_OPTIONS = UPTIME_VALID_INTERVALS_SEC.map(value => ({
  value,
  label: t('Every %s', getDuration(value)),
}));

const METHOD_OPTIONS = UPTIME_HTTP_METHOD_OPTIONS.map(value => ({value, label: value}));
const URL_SCHEMA = z.string().trim().min(1, t('Enter a URL to monitor'));

function ConnectedHttpSnippet() {
  const url = useUptimeDetectorFormField('url');
  const method = useUptimeDetectorFormField('method');
  const headers = useUptimeDetectorFormField('headers');
  const body = useUptimeDetectorFormField('body');
  const traceSampling = useUptimeDetectorFormField('traceSampling');

  if (!url) {
    return null;
  }

  return (
    <HTTPSnippet
      url={url}
      method={method}
      headers={headers}
      body={uptimeMethodHasBody(method) ? body : null}
      traceSampling={traceSampling}
    />
  );
}

export function UptimeDetectorFormDetectSection({step}: {step?: number}) {
  const form = useUptimeDetectorForm();
  const intervalSeconds = useUptimeDetectorFormField('intervalSeconds');
  const showBody = uptimeMethodHasBody(useUptimeDetectorFormField('method'));

  return (
    <Container>
      <FormSection step={step} title={t('Issue Detection')}>
        <Stack gap="md">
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
          <form.AppField name="headers">
            {field => (
              <field.Layout.Row label={t('Headers')}>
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
                <field.Switch checked={field.state.value} onChange={field.handleChange} />
              </field.Layout.Row>
            )}
          </form.AppField>
          <form.AppField
            name="downtimeThreshold"
            validators={{onDynamic: uptimeThresholdSchema}}
          >
            {field => {
              const threshold = field.state.value ?? UPTIME_DEFAULT_DOWNTIME_THRESHOLD;

              return (
                <field.Layout.Row
                  label={t('Failure Threshold')}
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
        </Stack>
        <ConnectedHttpSnippet />
      </FormSection>
    </Container>
  );
}
