import {VisuallyHidden} from '@react-aria/visually-hidden';
import {z} from 'zod';

import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {DataConditionType} from 'sentry/types/workflowEngine/dataConditions';
import {getResolutionDescription} from 'sentry/views/detectors/utils/getDetectorResolutionDescription';
import {
  getStaticDetectorThresholdPlaceholder,
  getStaticDetectorThresholdSuffix,
} from 'sentry/views/detectors/utils/metricDetectorSuffix';

import {
  useMetricDetectorForm,
  useMetricDetectorFormField,
  type MetricDetectorFormData,
} from './metricFormFields';

function validateResolutionThreshold(
  value: string | undefined,
  {conditionType, highThreshold, mediumThreshold}: MetricDetectorFormData
) {
  const condition = mediumThreshold || highThreshold;
  if (!conditionType || !value || !condition) {
    return;
  }

  const resolution = Number(value);
  const threshold = Number(condition);
  const isAbove = conditionType === DataConditionType.GREATER;

  if (
    Number.isFinite(resolution) &&
    Number.isFinite(threshold) &&
    (isAbove ? resolution >= threshold : resolution <= threshold)
  ) {
    return {
      message: t(
        'Resolution threshold must be %s than alert threshold (%s)',
        isAbove ? t('lower') : t('higher'),
        String(threshold)
      ),
    };
  }

  return;
}

export function ResolveSection() {
  const form = useMetricDetectorForm();
  const detectionType = useMetricDetectorFormField('detectionType');
  const highThreshold = useMetricDetectorFormField('highThreshold');
  const mediumThreshold = useMetricDetectorFormField('mediumThreshold');
  const conditionType = useMetricDetectorFormField('conditionType');
  const conditionComparisonAgo = useMetricDetectorFormField('conditionComparisonAgo');
  const resolutionStrategy = useMetricDetectorFormField('resolutionStrategy');
  const aggregate = useMetricDetectorFormField('aggregateFunction');

  if (detectionType === 'dynamic') {
    return null;
  }

  const thresholdSuffix = getStaticDetectorThresholdSuffix(aggregate);
  const isPercent = detectionType === 'percent';
  const thresholdPlaceholder = isPercent
    ? '0'
    : getStaticDetectorThresholdPlaceholder(aggregate);
  const resolutionThreshold = mediumThreshold || highThreshold || 0;
  const resolutionDescription = getResolutionDescription(
    isPercent
      ? {
          detectionType: 'percent',
          conditionType,
          highThreshold: highThreshold || 0,
          resolutionThreshold,
          comparisonDelta: conditionComparisonAgo ?? 3600,
          thresholdSuffix,
        }
      : {
          detectionType: 'static',
          conditionType,
          highThreshold: highThreshold || 0,
          resolutionThreshold,
          thresholdSuffix,
        }
  );

  return (
    <Stack gap="sm">
      <form.AppField name="resolutionStrategy">
        {field => (
          <field.RadioGroup
            value={field.state.value ?? 'default'}
            onChange={field.handleChange}
          >
            {({Item}) => (
              <Stack gap="sm">
                <VisuallyHidden>
                  <field.Meta.Label>{t('Resolution method')}</field.Meta.Label>
                </VisuallyHidden>
                <Item value="default" description={resolutionDescription}>
                  {t('Default')}
                </Item>
                <Item
                  value="custom"
                  description={t('Issue will be resolved when the query result is\u2026')}
                >
                  {t('Custom')}
                </Item>
              </Stack>
            )}
          </field.RadioGroup>
        )}
      </form.AppField>
      {resolutionStrategy === 'custom' && (
        <Flex align="center" gap="sm" marginLeft="xl" minHeight="36px">
          <Text>
            {conditionType === DataConditionType.GREATER
              ? t('Below or equal to')
              : t('Above or equal to')}
          </Text>
          <Container width="18ch">
            <form.AppField
              name="resolutionValue"
              validators={{
                onDynamic: z.string().min(1, t('Enter a resolution threshold')),
                onChangeListenTo: ['highThreshold', 'mediumThreshold', 'conditionType'],
                onChange: ({value, fieldApi}) =>
                  validateResolutionThreshold(value, fieldApi.form.state.values),
              }}
            >
              {field => (
                <field.Input
                  type="number"
                  size="xs"
                  aria-label={t('Resolution threshold')}
                  placeholder={thresholdPlaceholder}
                  required
                  step="any"
                  value={field.state.value ?? ''}
                  onChange={field.handleChange}
                  trailingItems={
                    <Text variant="muted" size="sm">
                      {isPercent ? '%' : thresholdSuffix}
                    </Text>
                  }
                />
              )}
            </form.AppField>
          </Container>
        </Flex>
      )}
    </Stack>
  );
}
