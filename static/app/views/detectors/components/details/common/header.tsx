import {Fragment} from 'react';

import {ProjectsBadge} from 'sentry/components/core/badge/projectsBadge';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {MonitorFeedbackButton} from 'sentry/views/detectors/components/monitorFeedbackButton';
import {
  makeMonitorBasePathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {getDetectorTypeLabel} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {TopBar} from 'sentry/views/navigation/topBar';

import {DisableDetectorAction, EditDetectorAction} from './actions';

type DetectorDetailsHeaderProps = {detector: Detector; useLocalDetailActions?: boolean};

function DetectorDetailsDefaultHeaderContent({detector}: {detector: Detector}) {
  const organization = useOrganization();
  const project = useProjectFromId({project_id: detector.projectId ?? undefined});

  return (
    <TopBar.Slot
      name="breadcrumbs"
      title={{
        type: 'page-title',
        label: detector.name,
        leadingGraphic: project ? (
          <ProjectsBadge
            projectPlatforms={project.platform ? [project.platform] : ['default']}
          />
        ) : (
          <Placeholder width="16px" height="16px" />
        ),
      }}
      items={[
        {
          type: 'link',
          label: t('Monitors'),
          to: makeMonitorBasePathname(organization.slug),
        },
        {
          type: 'link',
          label: getDetectorTypeLabel(detector.type),
          to: makeMonitorTypePathname(organization.slug, detector.type),
        },
      ]}
    />
  );
}

function DetectorDetailsDefaultActions({
  detector,
  useLocalDetailActions = false,
}: {
  detector: Detector;
  useLocalDetailActions?: boolean;
}) {
  const shouldUseLocalDetailActions =
    useLocalDetailActions ||
    detector.type === 'monitor_check_in_failure' ||
    detector.type === 'metric_issue' ||
    detector.type === 'uptime_domain_failure' ||
    detector.type === 'preprod_size_analysis' ||
    detector.type === 'session_health' ||
    detector.type === 'flag_rollout_guardrail';

  return (
    <Fragment>
      {shouldUseLocalDetailActions ? null : (
        <TopBar.Slot name="actions">
          <DisableDetectorAction detector={detector} />
          <EditDetectorAction detector={detector} />
        </TopBar.Slot>
      )}
      <MonitorFeedbackButton />
    </Fragment>
  );
}

export function DetectorDetailsHeader({
  detector,
  useLocalDetailActions = false,
}: DetectorDetailsHeaderProps) {
  return (
    <Fragment>
      <DetectorDetailsDefaultHeaderContent detector={detector} />
      <DetectorDetailsDefaultActions
        detector={detector}
        useLocalDetailActions={useLocalDetailActions}
      />
    </Fragment>
  );
}
