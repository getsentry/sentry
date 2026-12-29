import {
  MonitorsListRedirect,
  OpenPeriodRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function IncidentRedirect() {
  return (
    <OpenPeriodRedirect>
      <MonitorsListRedirect />
    </OpenPeriodRedirect>
  );
}
