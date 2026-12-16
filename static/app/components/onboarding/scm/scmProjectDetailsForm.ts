import {z} from 'zod';

import {useScrapsFormContext} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {
  buildIntegrationAction,
  buildNotificationSelection,
  type IntegrationChannel,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {
  type AlertRuleOptions,
  DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
  RuleAction,
} from 'sentry/views/projectInstall/issueAlertOptions';

import type {ProjectDetailsFormState} from './scmProjectDetailsTypes';

/**
 * `projectName` and `teamSlug` stay `undefined` until the user picks one, so
 * the page shows the derived default (repo or platform name, first admin team)
 * and keeps following it when the repository or platform changes.
 *
 * Parsing turns the notification fields into what a submit needs: the
 * selection saved with the session and the action sent with the rule, both
 * undefined unless integration alerts apply.
 */
export const scmProjectDetailsSchema = z
  .object({
    projectName: z.string().min(1, t('Please provide a project name')).optional(),
    teamSlug: z.string().optional(),
    alertRuleConfig: z.custom<AlertRuleOptions>(),
    notifyViaIntegration: z.boolean(),
    provider: z.string().nullable(),
    integrationId: z.string().nullable(),
    channel: z.custom<IntegrationChannel>().nullable(),
  })
  .refine(value => !requiresChannel(value) || value.channel !== null, {
    path: ['channel'],
    message: t('Please provide an integration channel for alert notifications'),
  })
  .transform(({provider, integrationId, channel, notifyViaIntegration, ...rest}) => {
    const notificationSelection = requiresChannel({...rest, notifyViaIntegration})
      ? buildNotificationSelection({provider, integrationId, channel})
      : undefined;
    return {
      ...rest,
      notificationSelection,
      integrationAction:
        notificationSelection &&
        buildIntegrationAction({...notificationSelection, channelId: channel?.channelId}),
    };
  });

export type ScmProjectDetailsValues = z.input<typeof scmProjectDetailsSchema>;

export const SCM_PROJECT_DETAILS_DEFAULT_VALUES: ScmProjectDetailsValues = {
  projectName: undefined,
  teamSlug: undefined,
  alertRuleConfig: DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
  notifyViaIntegration: false,
  provider: null,
  integrationId: null,
  channel: null,
};

/** Integration alerts only apply while the project gets an alert rule. */
function requiresChannel({
  alertRuleConfig,
  notifyViaIntegration,
}: {
  alertRuleConfig: AlertRuleOptions;
  notifyViaIntegration: boolean;
}) {
  return (
    notifyViaIntegration && alertRuleConfig.alertSetting !== RuleAction.CREATE_ALERT_LATER
  );
}

/**
 * Seeds the form from a restored session. The notification selection is not
 * seeded here: it needs the integrations query, see `useScmNotificationSeed`.
 */
export function getScmProjectDetailsDefaultValues(
  saved: ProjectDetailsFormState | undefined
): ScmProjectDetailsValues {
  return {
    ...SCM_PROJECT_DETAILS_DEFAULT_VALUES,
    projectName: isProjectNameManuallyModified(saved) ? saved?.projectName : undefined,
    teamSlug: saved?.teamSlug,
    alertRuleConfig: saved?.alertRuleConfig ?? DEFAULT_ISSUE_ALERT_OPTIONS_VALUES,
  };
}

function isProjectNameManuallyModified(
  projectDetailsForm: ProjectDetailsFormState | undefined
): boolean {
  if (!projectDetailsForm) {
    return false;
  }
  if (projectDetailsForm.wasNameManuallyModified !== undefined) {
    return projectDetailsForm.wasNameManuallyModified;
  }
  // Sessions stored before this flag existed contain an explicit project name.
  return projectDetailsForm.projectName !== undefined;
}

/**
 * The SCM project-details form, read from the `form.AppForm` the page renders.
 * Only call it from a component rendered inside that form.
 */
export function useScmProjectDetailsForm() {
  return useScrapsFormContext({defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES});
}
