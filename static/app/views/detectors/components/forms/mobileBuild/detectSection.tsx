import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconInfo} from '@sentry/icons/info';

import {InlineCode} from '@sentry/scraps/code';
import {Container as LayoutContainer, Flex, Stack} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t, tct} from 'sentry/locale';
import {
  DETECTOR_PRIORITY_LEVEL_TO_PRIORITY_LEVEL,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import {DetectorRadioCards} from 'sentry/views/detectors/components/forms/common/detectorRadioCards';
import {useDetectorFormProject} from 'sentry/views/detectors/components/forms/scraps/common/useDetectorFormProject';
import {PriorityDot} from 'sentry/views/detectors/components/priorityDot';
import {
  getMetricLabelForPlatform,
  guessPlatformForProject,
  isDiffThreshold,
  MEASUREMENT_OPTIONS,
  METRIC_OPTIONS,
} from 'sentry/views/settings/project/preprod/types';

import {
  getRequiredThresholdError,
  usePreprodDetectorForm,
  usePreprodDetectorFormField,
} from './mobileBuildFormData';

export function MobileBuildDetectSection() {
  const form = usePreprodDetectorForm();
  const thresholdType = usePreprodDetectorFormField('thresholdType');
  const platform = guessPlatformForProject(useDetectorFormProject());

  return (
    <Fragment>
      <Container>
        <FormSection step={2} title={t('Choose Your Measurement')}>
          <form.AppField name="measurement">
            {field => (
              <Fragment>
                <VisuallyHidden>
                  <field.Meta.Label>{t('Measurement')}</field.Meta.Label>
                </VisuallyHidden>
                <field.RadioGroup value={field.state.value} onChange={field.handleChange}>
                  {({Card}) => (
                    <DetectorRadioCards
                      Card={Card}
                      maxWidth="420px"
                      options={METRIC_OPTIONS.map(({value}) => ({
                        value,
                        label: getMetricLabelForPlatform(value, platform),
                      }))}
                    />
                  )}
                </field.RadioGroup>
              </Fragment>
            )}
          </form.AppField>
        </FormSection>
      </Container>

      <Container>
        <FormSection step={3} title={t('Issue Detection')}>
          <form.AppField name="thresholdType">
            {field => (
              <Fragment>
                <VisuallyHidden>
                  <field.Meta.Label>{t('Threshold type')}</field.Meta.Label>
                </VisuallyHidden>
                <field.RadioGroup value={field.state.value} onChange={field.handleChange}>
                  {({Card}) => (
                    <DetectorRadioCards Card={Card} options={MEASUREMENT_OPTIONS} />
                  )}
                </field.RadioGroup>
              </Fragment>
            )}
          </form.AppField>
          {isDiffThreshold(thresholdType) && (
            <Flex align="center" gap="sm">
              <IconInfo size="xs" />
              <Text variant="muted" size="sm">
                {tct(
                  "Compares against the previous build matching this monitor's filters, [platform], [packageName], and [buildConfiguration].",
                  {
                    platform: <InlineCode>platform</InlineCode>,
                    packageName: <InlineCode>package_name</InlineCode>,
                    buildConfiguration: <InlineCode>build_configuration</InlineCode>,
                  }
                )}
              </Text>
            </Flex>
          )}
          <Separator orientation="horizontal" />
          <Stack gap="sm">
            <Text bold>{t('Define threshold & set priority')}</Text>
            <Text variant="muted">
              {t('Issues will be created when the query value passes the set threshold.')}
            </Text>
            <Stack gap="lg">
              <PriorityRow priority={DetectorPriorityLevel.HIGH} />
              <PriorityRow priority={DetectorPriorityLevel.LOW} />
            </Stack>
          </Stack>
        </FormSection>
      </Container>
    </Fragment>
  );
}

function PriorityRow({
  priority,
}: {
  priority: DetectorPriorityLevel.HIGH | DetectorPriorityLevel.LOW;
}) {
  const form = usePreprodDetectorForm();
  const thresholdType = usePreprodDetectorFormField('thresholdType');
  const isHigh = priority === DetectorPriorityLevel.HIGH;
  const label = isHigh ? t('High priority') : t('Low priority');
  const name = isHigh ? 'highThreshold' : 'lowThreshold';
  const validateThresholds = (highThreshold: string) =>
    getRequiredThresholdError({
      highThreshold,
      lowThreshold: form.getFieldValue('lowThreshold'),
    });

  return (
    <form.AppField
      name={name}
      listeners={
        isHigh
          ? {
              // Show the requirement immediately, and let either field's changes clear it.
              onMount: ({fieldApi, value}) =>
                fieldApi.setErrorMap({
                  ...fieldApi.state.meta.errorMap,
                  onChange: validateThresholds(value),
                }),
            }
          : undefined
      }
      validators={
        isHigh
          ? {
              onChangeListenTo: ['lowThreshold'],
              onChange: ({value}) => validateThresholds(value),
            }
          : undefined
      }
    >
      {field => (
        <Flex align="center" gap="md">
          <PriorityDot priority={DETECTOR_PRIORITY_LEVEL_TO_PRIORITY_LEVEL[priority]} />
          <LayoutContainer width="120px">
            <field.Meta.Label>{label}</field.Meta.Label>
          </LayoutContainer>
          <LayoutContainer width="120px">
            <field.Input
              type="number"
              step="any"
              placeholder="-"
              value={field.state.value}
              onChange={field.handleChange}
            />
          </LayoutContainer>
          <Text variant="muted">{thresholdType === 'relative_diff' ? '%' : 'MB'}</Text>
        </Flex>
      )}
    </form.AppField>
  );
}
