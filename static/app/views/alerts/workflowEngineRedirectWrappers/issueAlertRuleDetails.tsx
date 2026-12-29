import {
  AutomationDetailsRedirect,
  AutomationsListRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function IssueAlertRuleDetailsRedirect() {
  return (
    <AutomationDetailsRedirect>
      <AutomationsListRedirect />
    </AutomationDetailsRedirect>
  );
}
