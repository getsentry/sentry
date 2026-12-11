import {lazy} from 'react';

import {DetectorEditRedirect} from 'sentry/views/alerts/workflowEngineRedirects';

const MetricAlertEdit = lazy(() =>
  import('sentry/views/alerts/edit').then(module => ({
    default: module.ProjectAlertsEditor,
  }))
);

export default function MetricAlertRuleEdit() {
  return (
    <DetectorEditRedirect>
      <MetricAlertEdit />
    </DetectorEditRedirect>
  );
}
