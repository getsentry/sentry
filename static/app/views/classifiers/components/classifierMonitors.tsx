import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {openModal} from '@sentry/scraps/modal';
import {Heading, Text} from '@sentry/scraps/text';

import {IssueCell} from 'sentry/components/workflowEngine/gridCell/issueCell';
import {TitleCell} from 'sentry/components/workflowEngine/gridCell/titleCell';
import {t, tct} from 'sentry/locale';
import {DetectorPriorityLevel} from 'sentry/types/workflowEngine/dataConditions';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {getExactDuration} from 'sentry/utils/duration/getExactDuration';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useClassifierMonitors} from 'sentry/views/classifiers/hooks/useClassifierMonitors';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getConditionDescription} from 'sentry/views/detectors/components/details/metric/detect';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {getNoPermissionToCreateMonitorsTooltip} from 'sentry/views/detectors/utils/monitorAccessMessages';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {CreateClassifierMonitorModal} from './createClassifierMonitorModal';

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

export function ClassifierMonitors({classifier}: {classifier: TelemetryClassifier}) {
  const organization = useOrganization();
  const {data: monitors} = useClassifierMonitors(classifier);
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
        <Button
          size="xs"
          disabled={!canCreate}
          tooltipProps={{
            title: canCreate ? undefined : getNoPermissionToCreateMonitorsTooltip(),
          }}
          onClick={() =>
            openModal(deps => (
              <CreateClassifierMonitorModal {...deps} classifier={classifier} />
            ))
          }
        >
          {monitors.length > 0 ? t('Add monitor') : t('Set up alerts')}
        </Button>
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
