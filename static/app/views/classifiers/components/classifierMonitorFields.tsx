import {z} from 'zod';

import {withFieldGroup} from '@sentry/scraps/form';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ScmIssueAlertNotificationOptions} from 'sentry/components/onboarding/scm/scmIssueAlertNotificationOptions';
import {t} from 'sentry/locale';
import {
  type IssueAlertNotificationProps,
  MultipleCheckboxOptions,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {
  AGGREGATE_OPTIONS,
  getDefaultMonitorSettings,
} from 'sentry/views/classifiers/hooks/useCreateClassifierMonitor';
import type {ClassifierDataset} from 'sentry/views/classifiers/types';
import {useIntervalChoices} from 'sentry/views/detectors/components/forms/metric/useIntervalChoices';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

export const ClassifierMonitorFields = withFieldGroup({
  defaultValues: getDefaultMonitorSettings('conversation'),
  props: {} as {
    dataset: ClassifierDataset;
    notificationProps: IssueAlertNotificationProps;
  },
  render: function ClassifierMonitorFieldsRender({group, dataset, notificationProps}) {
    const intervalChoices = useIntervalChoices({
      dataset: DetectorDataset.CLASSIFIERS,
      detectionType: 'static',
    });

    return (
      <Stack gap="lg">
        <Stack gap="xs">
          <Text>{t('When there are more than')}</Text>
          <Grid gap="md" columns={{zero: '1fr', xs: '1fr 1fr'}}>
            <group.AppField
              name="threshold"
              validators={{
                onDynamic: z.string().regex(/^\d+$/, t('Enter a whole number')),
              }}
            >
              {field => (
                <field.Input
                  type="number"
                  min="0"
                  aria-label={t('Alert threshold')}
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              )}
            </group.AppField>
            <group.AppField name="aggregate">
              {field => (
                <field.Select
                  aria-label={t('Alert metric')}
                  value={field.state.value}
                  options={AGGREGATE_OPTIONS[dataset]}
                  onChange={field.handleChange}
                  menuPortalTarget={document.body}
                />
              )}
            </group.AppField>
          </Grid>
        </Stack>
        <Stack gap="xs">
          <Text>{t('matching this classifier')}</Text>
          <group.AppField name="timeWindow">
            {field => (
              <field.Select
                aria-label={t('Alert interval')}
                value={field.state.value}
                options={intervalChoices.map(({value, label}) => ({
                  value,
                  label: t('in %s', label),
                }))}
                onChange={field.handleChange}
                menuPortalTarget={document.body}
              />
            )}
          </group.AppField>
        </Stack>
        <ScmIssueAlertNotificationOptions
          {...notificationProps}
          actions={notificationProps.actions.filter(
            action => action !== MultipleCheckboxOptions.EMAIL
          )}
        />
      </Stack>
    );
  },
});
