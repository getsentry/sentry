import {z} from 'zod';

import {translateAction} from 'sentry/components/onboarding/useCreateProjectWorkflow';
import {t} from 'sentry/locale';
import {
  DataConditionGroupLogicType,
  DataConditionType,
} from 'sentry/types/workflowEngine/dataConditions';
import {defined} from 'sentry/utils/defined';
import {MultipleCheckboxOptions} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useCreateAutomation} from 'sentry/views/automations/hooks';
import {getMonitorFormData} from 'sentry/views/classifiers/getMonitorFormData';
import type {
  ClassifierDataset,
  TelemetryClassifier,
} from 'sentry/views/classifiers/types';
import {
  DEFAULT_THRESHOLD_METRIC_FORM_DATA,
  metricDetectorFormDataToEndpointPayload,
} from 'sentry/views/detectors/components/forms/metric/metricFormData';
import {useCreateDetector} from 'sentry/views/detectors/hooks';
import {useScmNotificationAction} from 'sentry/views/projectInstall/issueAlertNotificationOptions';
import {getRequestDataFragment} from 'sentry/views/projectInstall/issueAlertOptions';

import {CONVERSATION_COUNT_FIELD, USER_COUNT_FIELD} from './useClassifiedCounts';

export const classifierMonitorSchema = z.object({
  aggregate: z.string(),
  threshold: z.string(),
  /** In seconds */
  timeWindow: z.number(),
});

type ClassifierMonitorSettings = z.infer<typeof classifierMonitorSchema>;

const USERS_OPTION = {value: USER_COUNT_FIELD, label: t('users')};

export const AGGREGATE_OPTIONS: Record<
  ClassifierDataset,
  Array<{label: string; value: string}>
> = {
  conversation: [
    {value: CONVERSATION_COUNT_FIELD, label: t('conversations')},
    USERS_OPTION,
  ],
  trace_spans: [{value: 'count()', label: t('spans')}, USERS_OPTION],
};

export function getDefaultMonitorSettings(
  dataset: ClassifierDataset
): ClassifierMonitorSettings {
  return {
    aggregate: AGGREGATE_OPTIONS[dataset][0]!.value,
    threshold: '10',
    timeWindow: 60 * 60,
  };
}

/** Creates a monitor on a classifier's results, and an alert that notifies about its issues. */
export function useCreateClassifierMonitor() {
  const {mutateAsync: createDetector} = useCreateDetector();
  const {mutateAsync: createAutomation} = useCreateAutomation();
  const {getIntegrationAction, notificationProps} = useScmNotificationAction();
  const integrationAction = getIntegrationAction({shouldCreateRule: true});

  const createMonitor = async (
    classifier: TelemetryClassifier,
    settings: ClassifierMonitorSettings
  ) => {
    const detector = await createDetector(
      metricDetectorFormDataToEndpointPayload({
        ...DEFAULT_THRESHOLD_METRIC_FORM_DATA,
        ...getMonitorFormData(classifier),
        aggregateFunction: settings.aggregate,
        interval: settings.timeWindow,
        highThreshold: settings.threshold,
        description: null,
        environment: '',
        owner: '',
        workflowIds: [],
      })
    );

    // A failure shows its own error, and the monitor can still be connected to an alert later.
    await createAutomation({
      name: detector.name,
      enabled: true,
      environment: null,
      config: {frequency: 0},
      detectorIds: [detector.id],
      triggers: {
        logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
        conditions: [
          DataConditionType.FIRST_SEEN_EVENT,
          DataConditionType.ISSUE_RESOLVED_TRIGGER,
          DataConditionType.REAPPEARED_EVENT,
          DataConditionType.REGRESSION_EVENT,
        ].map(type => ({type, comparison: true, conditionResult: true})),
      },
      actionFilters: [
        {
          logicType: DataConditionGroupLogicType.ALL,
          conditions: [],
          actions: [...getRequestDataFragment().actions, integrationAction]
            .filter(defined)
            .map(translateAction),
        },
      ],
    }).catch(() => {});
  };

  const missingChannelMessage =
    notificationProps.actions.includes(MultipleCheckboxOptions.INTEGRATION) &&
    !integrationAction
      ? t('Please provide an integration channel for alert notifications')
      : undefined;

  return {createMonitor, missingChannelMessage, notificationProps};
}
