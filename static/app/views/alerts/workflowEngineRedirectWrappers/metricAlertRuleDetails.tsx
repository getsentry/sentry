import {
  DetectorDetailsRedirect,
  MetricIssueRedirect,
  MonitorsListRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function MetricAlertRuleDetailsRedirect() {
  return (
    <MetricIssueRedirect>
      <DetectorDetailsRedirect>
        <MonitorsListRedirect />
      </DetectorDetailsRedirect>
    </MetricIssueRedirect>
  );
}
