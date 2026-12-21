import {useId} from 'react';
import styled from '@emotion/styled';

import {Checkbox} from '@sentry/scraps/checkbox';
import {useStore, withForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {
  MessagingIntegrationAnalyticsView,
  SetupMessagingIntegrationButton,
} from 'sentry/components/messagingIntegrations/setupMessagingIntegrationButton';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getIntegrationFeatureGate} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ScmCollapsibleReveal} from './scmCollapsibleReveal';
import {ScmMessagingIntegrationAlertRule} from './scmMessagingIntegrationAlertRule';
import {SCM_PROJECT_DETAILS_DEFAULT_VALUES} from './scmProjectDetailsForm';
import type {ScmNotificationSeed} from './useScmNotificationSeed';

/**
 * The plan feature the workflow action validator requires for a messaging
 * action. An org without it (e.g. one that installed an integration during a
 * trial and then downgraded) would fail the rule save, and the project it just
 * created would be rolled back, so the integration option is gated on it.
 */
const ALERT_RULE_INTEGRATION_FEATURES = [
  {featureGate: 'integrations-alert-rule', description: ''},
];

/**
 * SCM-styled notification options for the alert-frequency section. Lifts the
 * "Notify via" wording into a shared header (so the checkboxes read just
 * "Email" / "Integration ..."), and renders the messaging rule stacked
 * (`ScmMessagingIntegrationAlertRule`).
 */
export const ScmIssueAlertNotificationOptions = withForm({
  defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  props: {} as {notificationSeed: ScmNotificationSeed},
  render: function ScmIssueAlertNotificationOptionsRender({form, notificationSeed}) {
    const organization = useOrganization();
    const {IntegrationFeatures} = getIntegrationFeatureGate();
    const labelId = useId();
    const notifyViaIntegration = useStore(
      form.store,
      state => state.values.notifyViaIntegration
    );
    const {providersToIntegrations, querySuccess, shouldRenderSetupButton} =
      notificationSeed;

    if (!querySuccess) {
      return null;
    }

    return (
      <Stack gap="lg" padding="lg 0">
        <Text size="sm" bold variant="secondary" uppercase id={labelId}>
          {t('Notify via')}
        </Text>
        <Stack gap="md" width="100%" role="group" aria-labelledby={labelId}>
          <Stack gap="md">
            <Flex as="label" align="start" gap="md">
              <Checkbox checked disabled readOnly />
              <Text bold={false}>{t('Email')}</Text>
            </Flex>
            {shouldRenderSetupButton ? null : (
              <IntegrationFeatures
                organization={organization}
                features={ALERT_RULE_INTEGRATION_FEATURES}
              >
                {({disabled, disabledReason}) => (
                  <form.AppField name="notifyViaIntegration">
                    {field => (
                      <Tooltip
                        title={disabledReason}
                        disabled={!disabled}
                        containerDisplayMode="block"
                      >
                        <field.Checkbox
                          label={t('Integration (Slack, Discord, MS Teams, etc.)')}
                          disabled={disabled}
                          checked={field.state.value}
                          onChange={checked => {
                            field.handleChange(checked);
                            trackAnalytics(
                              'project_creation.notify_integration_toggled',
                              {organization, enabled: checked, variant: 'scm'}
                            );
                          }}
                        />
                      </Tooltip>
                    )}
                  </form.AppField>
                )}
              </IntegrationFeatures>
            )}
          </Stack>
          <ScmCollapsibleReveal open={!shouldRenderSetupButton && notifyViaIntegration}>
            <IndentedRule>
              <ScmMessagingIntegrationAlertRule
                form={form}
                providersToIntegrations={providersToIntegrations}
              />
            </IndentedRule>
          </ScmCollapsibleReveal>
        </Stack>
        {shouldRenderSetupButton && (
          <SetupMessagingIntegrationButton
            analyticsView={MessagingIntegrationAnalyticsView.PROJECT_CREATION}
            variant="scm"
          />
        )}
      </Stack>
    );
  },
});

// Indents the rule so its left edge lines up with the checkbox label text
// rather than the checkbox itself: the sm Checkbox box (16px) plus the label
// row's gap (space.md).
const IndentedRule = styled('div')`
  padding-left: calc(16px + ${p => p.theme.space.md});
`;
