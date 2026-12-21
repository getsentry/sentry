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
import {getMonitorFormData} from 'sentry/views/classifiers/getMonitorFormData';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getConditionDescription} from 'sentry/views/detectors/components/details/metric/detect';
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
            'aria-label': t('Monitor permissions'),
            title: canCreate ? undefined : getNoPermissionToCreateMonitorsTooltip(),
          }}
          to={{
            pathname: makeMonitorCreateSettingsPathname(organization.slug),
            query: {
              detectorType: 'metric_issue',
              draft: JSON.stringify(getMonitorFormData(classifier)),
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

/**
 * Design prototype: the Monitors sidebar section is replaced by a single
 * "Set up alerts" button in the page header, next to Disable and the
 * overflow menu.
 */
export function ClassifierSetUpAlertsButton({
  classifier,
}: {
  classifier: TelemetryClassifier;
}) {
  const organization = useOrganization();
  const canCreate = useCanEditDetector({
    detectorType: 'metric_issue',
    projectId: classifier.projectId,
  });
  const supportsAlerts = classifier.binaryThreshold !== null;

  return (
    <LinkButton
      disabled={!canCreate || !supportsAlerts}
      tooltipProps={{
        title: supportsAlerts
          ? canCreate
            ? undefined
            : getNoPermissionToCreateMonitorsTooltip()
          : t('Alerts are not available for this classifier.'),
      }}
      to={{
        pathname: makeMonitorCreateSettingsPathname(organization.slug),
        query: {
          detectorType: 'metric_issue',
          draft: JSON.stringify(getMonitorFormData(classifier)),
        },
      }}
    >
      {t('Set up alerts')}
    </LinkButton>
  );
}
