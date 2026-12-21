import {IconInfo} from '@sentry/icons/info';

import {Tag} from '@sentry/scraps/badge';
import {useStore, withForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {TagVariant} from '@sentry/scraps/theme';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  type AlertRuleOptions,
  RuleAction,
} from 'sentry/views/projectInstall/issueAlertOptions';

import {ScmAlertFrequency} from './scmAlertFrequency';
import {ScmCollapsibleReveal} from './scmCollapsibleReveal';
import {ScmCollapsibleSection} from './scmCollapsibleSection';
import {ScmIssueAlertNotificationOptions} from './scmIssueAlertNotificationOptions';
import {SCM_PROJECT_DETAILS_DEFAULT_VALUES} from './scmProjectDetailsForm';
import type {ScmNotificationSeed} from './useScmNotificationSeed';

/**
 * Alert-frequency configuration, rendered as a sibling of `ScmProjectDetailsCore`
 * and folded away behind a collapsible toggle. A submit that fails on the
 * channel opens the section, so the channel field and its error are on screen.
 */
export const ScmAlertFrequencySection = withForm({
  defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  props: {} as {notificationSeed: ScmNotificationSeed},
  render: function ScmAlertFrequencySectionRender({form, notificationSeed}) {
    const organization = useOrganization();
    const alertRuleConfig = useStore(form.store, state => state.values.alertRuleConfig);
    // Changes on each submit that leaves the channel with an error.
    const failedChannelSubmit = useStore(form.store, state =>
      state.fieldMeta.channel?.errors.length ? state.submissionAttempts : 0
    );

    const onAlertChange = <K extends keyof AlertRuleOptions>(
      key: K,
      value: AlertRuleOptions[K]
    ) => {
      form.setFieldValue('alertRuleConfig', {...alertRuleConfig, [key]: value});
      if (key === 'alertSetting') {
        trackAnalytics('project_creation.project_details_alert_selected', {
          organization,
          option: ALERT_SETTING_ANALYTICS_OPTION[value as RuleAction] ?? String(value),
          variant: 'scm',
        });
      } else if (key === 'threshold' || key === 'metric' || key === 'interval') {
        trackAnalytics('project_creation.alert_threshold_edited', {
          organization,
          field: key,
          variant: 'scm',
        });
      }
    };

    // Summarizes the current selection in the collapsed header.
    const alertSettingLabel: Record<RuleAction, [string, TagVariant]> = {
      [RuleAction.DEFAULT_ALERT]: [t('High priority issues'), 'info'],
      [RuleAction.CUSTOMIZED_ALERTS]: [t('Custom'), 'info'],
      [RuleAction.CREATE_ALERT_LATER]: [t('Off'), 'muted'],
    };
    // alertRuleConfig can come from restored session storage, so fall back to
    // the default if alertSetting holds an unknown value (avoids destructuring
    // undefined).
    const [label, variant] =
      alertSettingLabel[alertRuleConfig.alertSetting] ??
      alertSettingLabel[RuleAction.DEFAULT_ALERT];

    return (
      <ScmCollapsibleSection
        title={t('Alert frequency')}
        defaultExpanded={false}
        expandRequest={failedChannelSubmit}
        trailing={
          <Tag style={{minWidth: '0px'}} variant={variant}>
            <Text ellipsis variant="inherit">
              {label}
            </Text>
          </Tag>
        }
      >
        <Stack gap="lg">
          <ScmAlertFrequency {...alertRuleConfig} onFieldChange={onAlertChange} />
          {/* Animate alongside the custom threshold details to keep the form
        from jumping. */}
          <ScmCollapsibleReveal
            open={alertRuleConfig.alertSetting !== RuleAction.CREATE_ALERT_LATER}
          >
            <ScmIssueAlertNotificationOptions
              form={form}
              notificationSeed={notificationSeed}
            />
          </ScmCollapsibleReveal>
          <Flex gap="sm" align="center">
            <IconInfo size="md" variant="secondary" />
            <Text variant="secondary" size="md" density="comfortable" ellipsis>
              {t('You can always change alerts after project creation')}
            </Text>
          </Flex>
        </Stack>
      </ScmCollapsibleSection>
    );
  },
});

const ALERT_SETTING_ANALYTICS_OPTION: Record<RuleAction, string> = {
  [RuleAction.DEFAULT_ALERT]: 'high_priority',
  [RuleAction.CUSTOMIZED_ALERTS]: 'custom',
  [RuleAction.CREATE_ALERT_LATER]: 'create_later',
};
