import {z} from 'zod';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';

import {useCronDetectorForm} from './fields';

const recoveryThresholdError = t('Enter a whole number of 1 or more.');

export function CronDetectorFormResolveSection({step}: {step?: number}) {
  const form = useCronDetectorForm();

  return (
    <Container>
      <FormSection step={step} title={t('Issue Resolution')}>
        <form.AppField
          name="recoveryThreshold"
          validators={{
            onDynamic: z
              .int(recoveryThresholdError)
              .min(1, recoveryThresholdError)
              .nullable(),
          }}
        >
          {field => (
            <field.Layout.Row
              label={t('Recovery Tolerance')}
              hintText={t(
                'Resolve the issue when this many consecutive healthy check-ins are processed.'
              )}
              padding="0"
            >
              <field.Number
                min={1}
                placeholder="1"
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Row>
          )}
        </form.AppField>
      </FormSection>
    </Container>
  );
}
