import type {NotificationSelection} from 'sentry/utils/integrations/messagingIntegrationTypes';
import type {AlertRuleOptions} from 'sentry/views/projectInstall/issueAlertOptions';

export interface ProjectDetailsFormState {
  alertRuleConfig?: AlertRuleOptions;
  notificationSelection?: NotificationSelection;
  projectName?: string;
  teamSlug?: string;
  wasNameManuallyModified?: boolean;
}
