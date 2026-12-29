import {
  DetectorEditRedirect,
  MonitorsListRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function MetricAlertRuleEditRedirect() {
  return (
    <DetectorEditRedirect>
      <MonitorsListRedirect />
    </DetectorEditRedirect>
  );
}
