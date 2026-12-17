import {z} from 'zod';

import {defaultFormValidators, defineAppFieldGroup} from '@sentry/scraps/form';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ScmIssueAlertNotificationOptions} from 'sentry/components/onboarding/scm/scmIssueAlertNotificationOptions';
import {t} from 'sentry/locale';
import type {IssueAlertNotificationProps} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {AGGREGATE_OPTIONS} from 'sentry/views/classifiers/hooks/useCreateClassifierMonitor';
import type {ClassifierDataset} from 'sentry/views/classifiers/types';
import {useIntervalChoices} from 'sentry/views/detectors/components/forms/metric/useIntervalChoices';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

const monitorFields = defineAppFieldGroup(({strict}) => ({
  threshold: strict<string>(),
  aggregate: strict<string>(),
  timeWindow: strict<number>(),
}));

function ClassifierMonitorFieldsRender({
  fields,
  dataset,
  notificationProps,
}: {
  dataset: ClassifierDataset;
  fields: typeof monitorFields.fields;
  notificationProps: IssueAlertNotificationProps;
}) {
  const intervalChoices = useIntervalChoices({
    dataset: DetectorDataset.CLASSIFIERS,
    detectionType: 'static',
  });

  return (
    <Stack gap="lg">
      <Stack gap="xs">
        <Text>{t('When there are more than')}</Text>
        <Grid gap="md" columns={{zero: '1fr', xs: '1fr 1fr'}}>
          <fields.Field
            name="threshold"
            validators={defaultFormValidators(
              z.string().regex(/^\d+$/, t('Enter a whole number'))
            )}
          >
            {field => (
              <field.Input
                type="number"
                min="0"
                aria-label={t('Alert threshold')}
                value={field.value}
                onChange={field.handleChange}
              />
            )}
          </fields.Field>
          <fields.Field name="aggregate">
            {field => (
              <field.Select
                aria-label={t('Alert metric')}
                value={field.value}
                options={AGGREGATE_OPTIONS[dataset]}
                onChange={field.handleChange}
                menuPortalTarget={document.body}
              />
            )}
          </fields.Field>
        </Grid>
      </Stack>
      <Stack gap="xs">
        <Text>{t('matching this classifier')}</Text>
        <fields.Field name="timeWindow">
          {field => (
            <field.Select
              aria-label={t('Alert interval')}
              value={field.value}
              options={intervalChoices.map(({value, label}) => ({
                value,
                label: t('in %s', label),
              }))}
              onChange={field.handleChange}
              menuPortalTarget={document.body}
            />
          )}
        </fields.Field>
      </Stack>
      <ScmIssueAlertNotificationOptions {...notificationProps} />
    </Stack>
  );
}

export const ClassifierMonitorFields = monitorFields.bindComponent(
  ClassifierMonitorFieldsRender,
  'fields'
);
