import {
  DetectorDetailsRedirect,
  MonitorsListRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function MetricAlertRuleDetailsRedirect() {
  return (
    <DetectorDetailsRedirect>
      <MonitorsListRedirect />
    </DetectorDetailsRedirect>
  );
}
