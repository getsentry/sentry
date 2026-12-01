import {getDuration} from '@sentry/scraps/duration';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t, tct} from 'sentry/locale';

import {
  UPTIME_DEFAULT_RECOVERY_THRESHOLD,
  useUptimeDetectorForm,
  useUptimeDetectorFormField,
  uptimeThresholdSchema,
} from './fields';

export function UptimeDetectorResolveSection({step}: {step?: number}) {
  const form = useUptimeDetectorForm();
  const intervalSeconds = useUptimeDetectorFormField('intervalSeconds');

  return (
    <Container>
      <FormSection step={step} title={t('Issue Resolution')}>
        <form.AppField
          name="recoveryThreshold"
          validators={{onDynamic: uptimeThresholdSchema}}
        >
          {field => {
            const threshold = field.state.value ?? UPTIME_DEFAULT_RECOVERY_THRESHOLD;

            return (
              <field.Layout.Row
                label={t('Recovery Threshold')}
                hintText={tct(
                  'Issue resolved after [threshold] consecutive successes (after [uptime] of recovered uptime).',
                  {
                    threshold: <strong>{threshold}</strong>,
                    uptime: <strong>{getDuration(intervalSeconds * threshold)}</strong>,
                  }
                )}
              >
                <field.Number
                  min={1}
                  placeholder={t('Defaults to %s', UPTIME_DEFAULT_RECOVERY_THRESHOLD)}
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              </field.Layout.Row>
            );
          }}
        </form.AppField>
      </FormSection>
    </Container>
  );
}
