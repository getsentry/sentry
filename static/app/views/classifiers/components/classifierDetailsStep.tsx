import {useRef} from 'react';
import {IconAdd} from '@sentry/icons/add';

import {Button} from '@sentry/scraps/button';
import {ScrapsForm, useSelector} from '@sentry/scraps/form';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {IssueAlertNotificationProps} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {ENRICHMENT_ATTRIBUTE_PREFIX} from 'sentry/views/classifiers/constants';
import type {useClassifierForm} from 'sentry/views/classifiers/hooks/useClassifierForm';
import type {ClassifierDataset} from 'sentry/views/classifiers/types';

import {ClassifierAlertSection} from './classifierAlertSection';
import {ClassifierMonitorFields} from './classifierMonitorFields';
import {WizardBody, WizardFooter, WizardStep} from './wizardLayout';

export function ClassifierDetailsStep({
  canCreateMonitor,
  dataset,
  form,
  missingChannelMessage,
  notificationProps,
  onBack,
}: {
  canCreateMonitor: boolean;
  dataset: ClassifierDataset;
  form: ReturnType<typeof useClassifierForm>['form'];
  missingChannelMessage: string | undefined;
  notificationProps: IssueAlertNotificationProps;
  onBack: () => void;
}) {
  const attributeInputRef = useRef<HTMLInputElement>(null);
  const hasMonitor = useSelector(form.atom, state => state.values.hasMonitor);
  const disabledReason =
    canCreateMonitor && hasMonitor ? missingChannelMessage : undefined;

  return (
    <WizardStep>
      <ScrapsForm form={form}>
        <WizardBody maxWidth="622px">
          <form.Field name="name">
            {field => (
              <field.Layout.Stack
                label={t('Classifier title')}
                hintText={t('This is what the classifier is called within Sentry.')}
                required
              >
                <field.Input value={field.value} onChange={field.handleChange} />
              </field.Layout.Stack>
            )}
          </form.Field>
          <form.Field name="resultAttribute">
            {field => (
              <field.Layout.Stack
                label={t('Attribute name')}
                hintText={t(
                  'This is how the attribute is listed when it surfaces. This might be difficult to change later.'
                )}
                required
              >
                <field.Input
                  ref={attributeInputRef}
                  value={field.value}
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
              </field.Layout.Stack>
            )}
          </form.Field>
          {canCreateMonitor && (
            <ClassifierAlertSection
              hasMonitor={hasMonitor}
              onHasMonitorChange={value => form.setFieldValue('hasMonitor', value)}
            >
              <ClassifierMonitorFields
                form={form}
                fields={{
                  threshold: 'monitor.threshold',
                  aggregate: 'monitor.aggregate',
                  timeWindow: 'monitor.timeWindow',
                }}
                dataset={dataset}
                notificationProps={notificationProps}
              />
            </ClassifierAlertSection>
          )}
        </WizardBody>
      </ScrapsForm>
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
}
