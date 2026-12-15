import {Container as LayoutContainer} from '@sentry/scraps/layout';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {UptimeAssertionsControl} from 'sentry/views/detectors/components/uptime/assertions/field';

import {readUptimeAssertion, useUptimeDetectorForm} from './fields';

export function UptimeDetectorVerificationSection({step}: {step?: number}) {
  const form = useUptimeDetectorForm();

  return (
    <Container>
      <FormSection step={step} title={t('Verification')}>
        <form.AppField name="assertion">
          {field => (
            <field.Layout.Stack
              label={t('Assertions')}
              hintText={t(
                'Define conditions that must be met for the check to be considered successful.'
              )}
            >
              <field.Base<HTMLDivElement>>
                {fieldProps => (
                  <LayoutContainer
                    {...fieldProps}
                    role="group"
                    aria-label={t('Assertions')}
                    tabIndex={-1}
                    width="100%"
                  >
                    <UptimeAssertionsControl
                      value={readUptimeAssertion(field.state.value)}
                      onChange={field.handleChange}
                    />
                  </LayoutContainer>
                )}
              </field.Base>
            </field.Layout.Stack>
          )}
        </form.AppField>
      </FormSection>
    </Container>
  );
}
