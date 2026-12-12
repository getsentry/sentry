import {lazy} from 'react';

import {DetectorDetailsRedirect} from 'sentry/views/alerts/workflowEngineRedirects';

const UptimeAlertDetails = lazy(
  () => import('sentry/views/detectors/components/uptime/details')
);

export default function UptimeAlertRuleDetailsRedirect() {
  return (
    <DetectorDetailsRedirect>
      <UptimeAlertDetails />
    </DetectorDetailsRedirect>
  );
}
