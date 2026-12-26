import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import {IssueType, type Group} from 'sentry/types/group';
import type {ZoomRangeMs} from 'sentry/views/detectors/components/details/common/buildDetectorZoomQuery';
import {MetricIssueChart} from 'sentry/views/issueDetails/metricIssues/metricIssueChart';

interface InboxIssueKeyTelemetryProps {
  event: Event | undefined;
  group: Group;
  onZoom: (zoomRange: ZoomRangeMs) => void;
}

export function InboxIssueKeyTelemetry({
  event,
  group,
  onZoom,
}: InboxIssueKeyTelemetryProps) {
  if (group.issueType !== IssueType.METRIC_ISSUE) {
    return null;
  }
  // Without a detector from the event, the chart would show a placeholder forever
  if (!event?.occurrence?.evidenceData?.detectorId) {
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
