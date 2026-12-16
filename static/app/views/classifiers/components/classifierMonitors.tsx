import {useQuery} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {IssueCell} from 'sentry/components/workflowEngine/gridCell/issueCell';
import {TitleCell} from 'sentry/components/workflowEngine/gridCell/titleCell';
import {t, tct} from 'sentry/locale';
import {DetectorPriorityLevel} from 'sentry/types/workflowEngine/dataConditions';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {getExactDuration} from 'sentry/utils/duration/getExactDuration';
import {useOrganization} from 'sentry/utils/useOrganization';
import {CONVERSATION_COUNT_FIELD} from 'sentry/views/classifiers/hooks/useClassifiedCounts';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getResultField} from 'sentry/views/classifiers/utils';
import {getConditionDescription} from 'sentry/views/detectors/components/details/metric/detect';
import type {MetricDetectorFormData} from 'sentry/views/detectors/components/forms/metric/metricFormFields';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';
import {detectorListApiOptions} from 'sentry/views/detectors/hooks';
import {
  makeMonitorCreateSettingsPathname,
  makeMonitorDetailsPathname,
} from 'sentry/views/detectors/pathnames';
import {getNoPermissionToCreateMonitorsTooltip} from 'sentry/views/detectors/utils/monitorAccessMessages';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

function getThresholdLabel({conditionGroup, config, dataSources}: MetricDetector) {
  const {aggregate, timeWindow} = dataSources[0].queryObj.snubaQuery;
  const condition = conditionGroup?.conditions.find(
    ({conditionResult}) => conditionResult === DetectorPriorityLevel.HIGH
  );

  return (
    condition &&
    tct('[threshold] in [interval]', {
      threshold: getConditionDescription({aggregate, condition, config}),
      interval: getExactDuration(timeWindow),
    })
  );
}

function getMonitorDraft(classifier: TelemetryClassifier) {
  return {
    classifierId: Number(classifier.id),
    projectId: classifier.projectId,
    // Monitor names can't be longer than 200 characters.
    name: t('%s: too many matches', classifier.name).slice(0, 200),
    dataset: DetectorDataset.CLASSIFIERS,
    aggregateFunction:
      classifier.dataset === 'conversation' ? CONVERSATION_COUNT_FIELD : 'count()',
    query: `${getResultField(classifier.resultAttribute)}:>=${classifier.binaryThreshold}`,
  } satisfies Partial<MetricDetectorFormData>;
}

export function ClassifierMonitors({classifier}: {classifier: TelemetryClassifier}) {
  const organization = useOrganization();
  const {data: monitors} = useQuery(
    detectorListApiOptions(organization, {
      projects: [Number(classifier.projectId)],
      query: `classifier:${classifier.id}`,
      sortBy: '-id',
      type: 'metric_issue',
    })
  );
  const canCreate = useCanEditDetector({
    detectorType: 'metric_issue',
    projectId: classifier.projectId,
  });

  if (!monitors || classifier.binaryThreshold === null) {
    return null;
  }

  return (
    <Stack as="section" gap="md" aria-label={t('Monitors')}>
      <Flex align="center" justify="between">
        <Heading as="h3" size="md">
          {t('Monitors')}
        </Heading>
        <LinkButton
          size="xs"
          disabled={!canCreate}
          tooltipProps={{
            title: canCreate ? undefined : getNoPermissionToCreateMonitorsTooltip(),
          }}
          to={{
            pathname: makeMonitorCreateSettingsPathname(organization.slug),
            query: {
              detectorType: 'metric_issue',
              draft: JSON.stringify(getMonitorDraft(classifier)),
            },
          }}
        >
          {monitors.length > 0 ? t('Add monitor') : t('Set up alerts')}
        </LinkButton>
      </Flex>
      {monitors.map(monitor => (
        <Stack key={monitor.id} gap="xs" padding="md" borderColor="primary" radius="md">
          <TitleCell
            name={monitor.name}
            link={makeMonitorDetailsPathname(organization.slug, monitor.id)}
            disabled={!monitor.enabled}
            details={getThresholdLabel(monitor)}
          />
          {monitor.latestGroup && <IssueCell group={monitor.latestGroup} />}
        </Stack>
      ))}
      {monitors.length === 0 && (
        <Text variant="muted">
          {t('Get an issue when this classifier has too many matches.')}
        </Text>
      )}
    </Stack>
  );
}
