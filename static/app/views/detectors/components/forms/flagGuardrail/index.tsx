import {useCallback, useContext} from 'react';
import {useTheme} from '@emotion/react';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {NumberField} from 'sentry/components/forms/fields/numberField';
import {SegmentedRadioField} from 'sentry/components/forms/fields/segmentedRadioField';
import {SelectField} from 'sentry/components/forms/fields/selectField';
import {TextField} from 'sentry/components/forms/fields/textField';
import {FormContext} from 'sentry/components/forms/formContext';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {
  DETECTOR_PRIORITY_LEVEL_TO_PRIORITY_LEVEL,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {FlagGuardrailDetector} from 'sentry/types/workflowEngine/detectors';
import {AutomateSectionDeprecated} from 'sentry/views/detectors/components/forms/automateSection';
import {IssueOwnershipSection} from 'sentry/views/detectors/components/forms/common/issueOwnershipSection';
import {ProjectSection} from 'sentry/views/detectors/components/forms/common/projectSection';
import {EditDetectorLayout} from 'sentry/views/detectors/components/forms/editDetectorLayout';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/newDetectorLayout';
import {PriorityDot} from 'sentry/views/detectors/components/priorityDot';
import {useHealthMarkers} from 'sentry/views/explore/sessions/api';
import {GROUP_BY_OPTIONS} from 'sentry/views/explore/sessions/content';
import {SessionsSearchBar} from 'sentry/views/explore/sessions/sessionsSearchBar';

import {
  FLAG_GUARDRAIL_DEFAULT_FORM_DATA,
  FLAG_GUARDRAIL_FORM_FIELDS as FIELDS,
  flagGuardrailFormDataToEndpointPayload,
  flagGuardrailSavedDetectorToFormData,
  useFlagGuardrailFormField,
  type FlagGuardrailFormData,
} from './flagGuardrailFormData';

const WINDOW_CHOICES = [
  {value: '3600', label: t('1 hour')},
  {value: '21600', label: t('6 hours')},
  {value: '86400', label: t('1 day')},
  {value: '604800', label: t('7 days')},
];

function FlagGuardrailDetectorForm() {
  const theme = useTheme();
  const {form} = useContext(FormContext);
  const metric = useFlagGuardrailFormField(FIELDS.metric) ?? 'healthy_rate';
  const query = useFlagGuardrailFormField(FIELDS.query) ?? '';
  const projectId = useFlagGuardrailFormField(FIELDS.projectId);
  const {markers} = useHealthMarkers({
    projects: projectId ? [Number(projectId)] : undefined,
  });

  const handleSearch = useCallback(
    (searchQuery: string) => form?.setValue(FIELDS.query, searchQuery),
    [form]
  );

  // Conversation markers can't guard a rollout.
  const markerChoices = markers
    .filter(marker => marker.kind !== 'conversation' && marker.source !== 'classifier')
    .map(marker => ({value: marker.id, label: marker.name}));

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.lg}>
      <ProjectSection step={1} />
      <Container>
        <FormSection
          step={2}
          title={t('Choose the Flag')}
          description={t(
            'Sessions carry the flag under flags.<key>. Each session is counted once, under its last value of the flag.'
          )}
        >
          <TextField
            name={FIELDS.flag}
            label={t('Flag key')}
            placeholder={t('e.g. fast_checkout')}
            inline={false}
            flexibleControlStateSize
            stacked
            required
            preserveOnUnmount
          />
          <Flex gap="md">
            <TextField
              name={FIELDS.treatment}
              label={t('Rolled-out value')}
              inline={false}
              flexibleControlStateSize
              stacked
              preserveOnUnmount
            />
            <TextField
              name={FIELDS.control}
              label={t('Compared with')}
              inline={false}
              flexibleControlStateSize
              stacked
              preserveOnUnmount
            />
          </Flex>
        </FormSection>
      </Container>

      <Container>
        <FormSection
          step={3}
          title={t('Choose What Is Bad')}
          description={t(
            'The share of bad sessions with the flag on is compared with the share with it off, in the same release.'
          )}
        >
          <SegmentedRadioField
            name={FIELDS.metric}
            inline={false}
            flexibleControlStateSize
            preserveOnUnmount
            choices={[
              ['healthy_rate', t('Unhealthy sessions')],
              ['crash_free_rate', t('Crashed sessions')],
              ['marker_rate', t('Health marker')],
            ]}
          />
          {metric === 'marker_rate' && (
            <SelectField
              name={FIELDS.markerId}
              label={t('Health marker')}
              inline={false}
              flexibleControlStateSize
              stacked
              required
              options={markerChoices}
              preserveOnUnmount
            />
          )}
          <Stack gap="sm">
            <Text bold>{t('Sessions')}</Text>
            <SessionsSearchBar
              initialQuery={query}
              searchSource="flag_guardrail_detector_form"
              onSearch={handleSearch}
              placeholder={t('All sessions, or e.g. environment:production')}
            />
          </Stack>
          <SelectField
            name={FIELDS.cohorts}
            label={t('Cohorts')}
            help={t(
              'Each value of these attributes is also compared on its own, so the issue names who it hurts.'
            )}
            inline={false}
            flexibleControlStateSize
            stacked
            multiple
            creatable
            allowClear
            placeholder={t('Whole releases only')}
            options={GROUP_BY_OPTIONS.map(key => ({value: key, label: key}))}
            preserveOnUnmount
          />
        </FormSection>
      </Container>

      <Container>
        <FormSection step={4} title={t('Issue Detection')}>
          <SelectField
            name={FIELDS.timeWindow}
            label={t('Over the last')}
            inline={false}
            flexibleControlStateSize
            stacked
            options={WINDOW_CHOICES}
            preserveOnUnmount
          />
          <Stack gap="md">
            <Text bold>{t('Set priority')}</Text>
            <Text variant="muted" size="sm">
              {t(
                'Issues are created when flag-on sessions are worse than flag-off ones by more than these points, and the difference is significant.'
              )}
            </Text>
            <ThresholdRow priority={DetectorPriorityLevel.HIGH} />
            <ThresholdRow priority={DetectorPriorityLevel.MEDIUM} />
          </Stack>
          <Flex gap="md">
            <NumberField
              name={FIELDS.minZ}
              label={t('Significance (z-score)')}
              help={t('A smaller difference could be noise and opens no issue.')}
              inline={false}
              flexibleControlStateSize
              stacked
              min={1}
              max={10}
              step={0.1}
              preserveOnUnmount
            />
            <NumberField
              name={FIELDS.minSessions}
              label={t('Fewest sessions per arm')}
              inline={false}
              flexibleControlStateSize
              stacked
              min={1}
              preserveOnUnmount
            />
          </Flex>
        </FormSection>
      </Container>
      <IssueOwnershipSection step={5} />
      <AutomateSectionDeprecated step={6} />
    </Stack>
  );
}

function ThresholdRow({
  priority,
}: {
  priority: DetectorPriorityLevel.HIGH | DetectorPriorityLevel.MEDIUM;
}) {
  const isHigh = priority === DetectorPriorityLevel.HIGH;
  return (
    <Flex align="center" gap="md">
      <PriorityDot priority={DETECTOR_PRIORITY_LEVEL_TO_PRIORITY_LEVEL[priority]} />
      <Text style={{minWidth: 120}}>
        {isHigh ? t('High priority') : t('Medium priority')}
      </Text>
      <NumberField
        name={isHigh ? FIELDS.highThreshold : FIELDS.lowThreshold}
        aria-label={
          isHigh ? t('High priority threshold') : t('Medium priority threshold')
        }
        placeholder="-"
        hideLabel
        inline
        flexibleControlStateSize
        required={isHigh}
        preserveOnUnmount
      />
      <Text variant="muted">{t('pts')}</Text>
    </Flex>
  );
}

export function NewFlagGuardrailDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: FlagGuardrailDetector;
}) {
  return (
    <NewDetectorLayout<
      FlagGuardrailFormData,
      ReturnType<typeof flagGuardrailFormDataToEndpointPayload>
    >
      detectorType="flag_rollout_guardrail"
      formDataToEndpointPayload={flagGuardrailFormDataToEndpointPayload}
      initialFormData={
        duplicateDetector
          ? flagGuardrailSavedDetectorToFormData(duplicateDetector)
          : FLAG_GUARDRAIL_DEFAULT_FORM_DATA
      }
    >
      <FlagGuardrailDetectorForm />
    </NewDetectorLayout>
  );
}

export function EditExistingFlagGuardrailDetectorForm({
  detector,
}: {
  detector: FlagGuardrailDetector;
}) {
  return (
    <EditDetectorLayout
      detector={detector}
      formDataToEndpointPayload={flagGuardrailFormDataToEndpointPayload}
      savedDetectorToFormData={flagGuardrailSavedDetectorToFormData}
    >
      <FlagGuardrailDetectorForm />
    </EditDetectorLayout>
  );
}
