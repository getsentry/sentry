import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import {IssueType, type Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import type {ZoomRangeMs} from 'sentry/views/detectors/components/details/common/buildDetectorZoomQuery';
import {MetricIssueChart} from 'sentry/views/issueDetails/metricIssues/metricIssueChart';
import {useSyncDetectorDetails} from 'sentry/views/issueDetails/useSyncDetectorDetails';

interface InboxIssueKeyTelemetryProps {
  event: Event | undefined;
  group: Group;
  isEventPending: boolean;
  onZoom: (zoomRange: ZoomRangeMs) => void;
  project: Project;
}

export function InboxIssueKeyTelemetry({
  event,
  group,
  isEventPending,
  onZoom,
  project,
}: InboxIssueKeyTelemetryProps) {
  // The metric chart reads the detector from issue details context
  useSyncDetectorDetails({event, project});

  if (group.issueType !== IssueType.METRIC_ISSUE) {
    return null;
  }
  // Without a detector from the event, the chart would show a placeholder forever
  if (!isEventPending && !event?.occurrence?.evidenceData?.detectorId) {
    return null;
  }

  return (
    <Container
      as="section"
      aria-label={t('Metric history')}
      borderColor="primary"
      radius="md"
    >
      <MetricIssueChart group={group} event={event} onZoom={onZoom} />
    </Container>
  );
}
