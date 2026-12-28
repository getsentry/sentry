import {
  AutomationEditRedirect,
  AutomationsListRedirect,
} from 'sentry/views/alerts/workflowEngineRedirects';

export default function IssueAlertRuleEditRedirect() {
  return (
    <AutomationEditRedirect>
      <AutomationsListRedirect />
    </AutomationEditRedirect>
  );
}
