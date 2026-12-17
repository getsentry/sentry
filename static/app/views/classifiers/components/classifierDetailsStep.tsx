import {useRef} from 'react';
import {IconAdd} from '@sentry/icons/add';

import {Button} from '@sentry/scraps/button';
import {useStore, withForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {IssueAlertNotificationProps} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {ENRICHMENT_ATTRIBUTE_PREFIX} from 'sentry/views/classifiers/constants';
import {getDefaultMonitorSettings} from 'sentry/views/classifiers/hooks/useCreateClassifierMonitor';
import type {ClassifierDataset} from 'sentry/views/classifiers/types';

import {ClassifierAlertSection} from './classifierAlertSection';
import {ClassifierMonitorFields} from './classifierMonitorFields';
import {WizardBody, WizardFooter, WizardStep} from './wizardLayout';

export const ClassifierDetailsStep = withForm({
  defaultValues: {
    name: '',
    resultAttribute: '',
    hasMonitor: false,
    monitor: getDefaultMonitorSettings('conversation'),
  },
  props: {} as {
    canCreateMonitor: boolean;
    dataset: ClassifierDataset;
    missingChannelMessage: string | undefined;
    notificationProps: IssueAlertNotificationProps;
    onBack: () => void;
  },
  render: function ClassifierDetailsStepRender({
    canCreateMonitor,
    dataset,
    form,
    missingChannelMessage,
    notificationProps,
    onBack,
  }) {
    const attributeInputRef = useRef<HTMLInputElement>(null);
    const hasMonitor = useStore(form.store, state => state.values.hasMonitor);
    const disabledReason =
      canCreateMonitor && hasMonitor ? missingChannelMessage : undefined;

    return (
      <WizardStep>
        <form.AppForm form={form}>
          <WizardBody maxWidth="622px">
            <form.AppField name="name">
              {field => (
                // Design prototype: help text sits right under the label, as in
                // the alert section below.
                <field.Layout.Stack label={t('Classifier title')} required>
                  <Stack gap="sm">
                    <Text size="sm" variant="muted">
                      {t('This is what the classifier is called within Sentry.')}
                    </Text>
                    <field.Input
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </Stack>
                </field.Layout.Stack>
              )}
            </form.AppField>
            <form.AppField name="resultAttribute">
              {field => (
                <field.Layout.Stack label={t('Attribute name')} required>
                  <Stack gap="sm">
                    <Text size="sm" variant="muted">
                      {t(
                        'This is how the attribute is listed when it surfaces. This might be difficult to change later.'
                      )}
                    </Text>
                    <field.Input
                      ref={attributeInputRef}
                      value={field.state.value}
                      onChange={field.handleChange}
                      leadingItems={
                        <Text
                          monospace
                          variant="muted"
                          onClick={() => attributeInputRef.current?.focus()}
                        >
                          {ENRICHMENT_ATTRIBUTE_PREFIX}
                        </Text>
                      }
                    />
                  </Stack>
                </field.Layout.Stack>
              )}
            </form.AppField>
            {canCreateMonitor && (
              <ClassifierAlertSection
                hasMonitor={hasMonitor}
                onHasMonitorChange={value => form.setFieldValue('hasMonitor', value)}
              >
                <ClassifierMonitorFields
                  form={form}
                  fields="monitor"
                  dataset={dataset}
                  notificationProps={notificationProps}
                />
              </ClassifierAlertSection>
            )}
          </WizardBody>
        </form.AppForm>
        <WizardFooter step={2}>
          <Button onClick={onBack}>{t('Back')}</Button>
          <form.Subscribe selector={state => state.isSubmitting}>
            {isSubmitting => (
              <Button
                type="submit"
                form={form.formId}
                variant="primary"
                icon={<IconAdd />}
                busy={isSubmitting}
                disabled={isSubmitting || !!disabledReason}
                tooltipProps={{title: disabledReason}}
              >
                {t('Create classifier')}
              </Button>
            )}
          </form.Subscribe>
        </WizardFooter>
      </WizardStep>
    );
  },
});
