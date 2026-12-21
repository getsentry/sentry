import {memo} from 'react';

import {Stack} from '@sentry/scraps/layout';

import {Card} from 'sentry/components/workflowEngine/ui/card';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ActionThrottleSelectField} from './forms/actionThrottleSelectField';
import {EnvironmentSelector} from './forms/environmentSelector';
import {useSetAutomaticAutomationName} from './forms/useSetAutomaticAutomationName';
import {AutomationAlertPreview} from './automationAlertPreview';
import {AutomationBuilder} from './automationBuilder';
import {EditConnectedMonitors} from './editConnectedMonitors';

// Reads the builder context, so it lives in its own component to keep
// AutomationForm from re-rendering on every builder change
function AutomaticAutomationName() {
  useSetAutomaticAutomationName();
  return null;
}

// Memoized so builder edits (which re-render the page root) only re-render the
// builder subtree via context, not the monitors, environment and throttle fields
export const AutomationForm = memo(function AutomationForm() {
  const organization = useOrganization();

  return (
    <Stack gap="lg">
      <AutomaticAutomationName />
      <EditConnectedMonitors />
      <Card>
        <FormSection
          title={t('Filter Issues')}
          description={t('Only get alerted on Issues from these environments.')}
        >
          <EnvironmentSelector />
        </FormSection>
      </Card>
      <Card>
        <FormSection title={t('Alert Builder')}>
          <AutomationBuilder />
        </FormSection>
      </Card>
      <Card>
        <FormSection
          title={t('Throttling')}
          description={t('Set how often this alert can be triggered for a given issue.')}
        >
          <ActionThrottleSelectField />
        </FormSection>
      </Card>
      {organization.features.includes('workflow-alert-previews') && (
        <Card>
          <FormSection
            title={t('Preview Alerts')}
            description={t(
              'See an estimation of which issues would have triggered this alert over the past 7 days. '
            )}
          >
            <AutomationAlertPreview />
          </FormSection>
        </Card>
      )}
    </Stack>
  );
});
