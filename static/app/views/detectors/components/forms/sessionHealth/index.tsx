import {Fragment, useCallback, useContext} from 'react';
import {useTheme} from '@emotion/react';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {NumberField} from 'sentry/components/forms/fields/numberField';
import {SegmentedRadioField} from 'sentry/components/forms/fields/segmentedRadioField';
import {SelectField} from 'sentry/components/forms/fields/selectField';
import {FormContext} from 'sentry/components/forms/formContext';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {
  DETECTOR_PRIORITY_LEVEL_TO_PRIORITY_LEVEL,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {SessionHealthDetector} from 'sentry/types/workflowEngine/detectors';
import {AutomateSectionDeprecated} from 'sentry/views/detectors/components/forms/automateSection';
import {IssueOwnershipSection} from 'sentry/views/detectors/components/forms/common/issueOwnershipSection';
import {ProjectSection} from 'sentry/views/detectors/components/forms/common/projectSection';
import {EditDetectorLayout} from 'sentry/views/detectors/components/forms/editDetectorLayout';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/newDetectorLayout';
import {PriorityDot} from 'sentry/views/detectors/components/priorityDot';
import {useHealthMarkers, useSessionClassifiers} from 'sentry/views/explore/sessions/api';
import {GROUP_BY_OPTIONS} from 'sentry/views/explore/sessions/content';
import {SessionsSearchBar} from 'sentry/views/explore/sessions/sessionsSearchBar';

import {SESSION_HEALTH_DRAFT_SCHEMA} from './sessionHealthDraftConfig';
import {
  DEFAULT_BURN_RATE_HIGH,
  DEFAULT_BURN_RATE_LOW,
  isGoodMetric,
  SESSION_HEALTH_DEFAULT_FORM_DATA,
  SESSION_HEALTH_FORM_FIELDS as FIELDS,
  sessionHealthFormDataToEndpointPayload,
  sessionHealthSavedDetectorToFormData,
  useSessionHealthFormField,
  type SessionHealthFormData,
} from './sessionHealthFormData';

const WINDOW_CHOICES = [
  {value: '900', label: t('15 minutes')},
  {value: '3600', label: t('1 hour')},
  {value: '21600', label: t('6 hours')},
  {value: '86400', label: t('1 day')},
];

function SessionHealthDetectorForm() {
  const theme = useTheme();
  const {form} = useContext(FormContext);
  const mode = useSessionHealthFormField(FIELDS.mode) ?? 'threshold';
  const metric = useSessionHealthFormField(FIELDS.metric) ?? 'marker_rate';
  const query = useSessionHealthFormField(FIELDS.query) ?? '';
  const alertOn = useSessionHealthFormField(FIELDS.alertOn) ?? 'burn_rate';
  const projectId = useSessionHealthFormField(FIELDS.projectId);
  const {markers} = useHealthMarkers({
    projects: projectId ? [Number(projectId)] : undefined,
  });
  const {classifiers} = useSessionClassifiers();

  const handleSearch = useCallback(
    (searchQuery: string) => form?.setValue(FIELDS.query, searchQuery),
    [form]
  );

  // Conversation markers are read from classifier results: alert on the classifier.
  const markerChoices = markers
    .filter(marker => marker.kind !== 'conversation' && marker.source !== 'classifier')
    .map(marker => ({value: marker.id, label: marker.name}));
  const classifierChoices = classifiers.map(classifier => ({
    value: classifier.attribute,
    label: classifier.name,
  }));
  const unit =
    mode === 'threshold' ? '%' : mode === 'anomaly' ? t('z-score') : t('× burn rate');
  const isBudget = mode === 'slo' && alertOn === 'budget_consumed';

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.lg}>
      <ProjectSection step={1} />
      <Container>
        <FormSection
          step={2}
          title={t('Choose the Rate')}
          description={t(
            'A health marker, or the healthy, crash-free or classifier rate of your sessions. Each session counts once.'
          )}
        >
          <SegmentedRadioField
            name={FIELDS.metric}
            inline={false}
            flexibleControlStateSize
            preserveOnUnmount
            choices={[
              ['marker_rate', t('Health marker')],
              ['healthy_rate', t('Healthy sessions')],
              ['crash_free_rate', t('Crash-free sessions')],
              ['classifier_rate', t('Classifier')],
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
          {metric === 'classifier_rate' && (
            <SelectField
              name={FIELDS.classifier}
              label={t('Classifier')}
              help={t('Of the sessions the classifier looked at, the share it matched.')}
              inline={false}
              flexibleControlStateSize
              stacked
              required
              options={classifierChoices}
              preserveOnUnmount
            />
          )}
          <Stack gap="sm">
            <Text bold>{t('Sessions')}</Text>
            <SessionsSearchBar
              initialQuery={query}
              searchSource="session_health_detector_form"
              onSearch={handleSearch}
              placeholder={t('All sessions, or e.g. release:2.4.0')}
            />
          </Stack>
          <SelectField
            name={FIELDS.groupBy}
            label={t('Cohort')}
            help={t(
              'Evaluate each value of this attribute on its own, under its own issue. Each session is counted under its last value.'
            )}
            inline={false}
            flexibleControlStateSize
            stacked
            allowClear
            creatable
            placeholder={t('The whole project')}
            options={GROUP_BY_OPTIONS.map(key => ({value: key, label: key}))}
            preserveOnUnmount
          />
        </FormSection>
      </Container>

      <Container>
        <FormSection step={3} title={t('Issue Detection')}>
          <SegmentedRadioField
            name={FIELDS.mode}
            inline={false}
            flexibleControlStateSize
            preserveOnUnmount
            choices={[
              ['threshold', t('Threshold'), t('The rate passes a number.')],
              ['anomaly', t('Anomaly'), t('The rate moves away from the week before.')],
              ['slo', t('SLO'), t('An objective, alerting on its error budget.')],
            ]}
            onChange={(value: string) => {
              if (value === 'slo' && form) {
                form.setValue(FIELDS.highThreshold, DEFAULT_BURN_RATE_HIGH);
                form.setValue(FIELDS.lowThreshold, DEFAULT_BURN_RATE_LOW);
              }
            }}
          />
          {mode === 'slo' && (
            <Fragment>
              <Flex align="center" gap="md">
                <NumberField
                  name={FIELDS.objective}
                  label={
                    isGoodMetric(metric)
                      ? t('Objective: at least')
                      : t('Objective: no more than')
                  }
                  inline={false}
                  flexibleControlStateSize
                  stacked
                  required
                  min={0}
                  max={100}
                  step={0.01}
                  preserveOnUnmount
                />
                <Text variant="muted">{t('% of sessions')}</Text>
                <NumberField
                  name={FIELDS.sloWindowDays}
                  label={t('Over')}
                  inline={false}
                  flexibleControlStateSize
                  stacked
                  min={1}
                  max={30}
                  preserveOnUnmount
                />
                <Text variant="muted">{t('days')}</Text>
              </Flex>
              <SegmentedRadioField
                name={FIELDS.alertOn}
                inline={false}
                flexibleControlStateSize
                preserveOnUnmount
                choices={[
                  [
                    'burn_rate',
                    t('Burn rate'),
                    t('Spending the error budget too fast, now.'),
                  ],
                  [
                    'budget_consumed',
                    t('Budget spent'),
                    t('Share of the window’s error budget already spent.'),
                  ],
                ]}
              />
            </Fragment>
          )}
          {!isBudget && (
            <SelectField
              name={FIELDS.timeWindow}
              label={mode === 'slo' ? t('Burn rate window') : t('Over the last')}
              inline={false}
              flexibleControlStateSize
              stacked
              options={WINDOW_CHOICES}
              preserveOnUnmount
            />
          )}
          <Stack gap="md">
            <Text bold>{t('Set priority')}</Text>
            <Text variant="muted" size="sm">
              {mode === 'threshold' && isGoodMetric(metric)
                ? t('Issues are created when the rate falls under these values.')
                : isBudget
                  ? t(
                      'Issues are created when this share of the budget is spent, e.g. 100%.'
                    )
                  : t('Issues are created when the value passes these numbers.')}
            </Text>
            <ThresholdRow
              priority={DetectorPriorityLevel.HIGH}
              unit={isBudget ? '×' : unit}
            />
            <ThresholdRow
              priority={DetectorPriorityLevel.MEDIUM}
              unit={isBudget ? '×' : unit}
            />
          </Stack>
          <NumberField
            name={FIELDS.minSessions}
            label={t('Fewest sessions')}
            help={t('A cohort with fewer sessions in the window is not evaluated.')}
            inline={false}
            flexibleControlStateSize
            stacked
            min={1}
            preserveOnUnmount
          />
        </FormSection>
      </Container>
      <IssueOwnershipSection step={4} />
      <AutomateSectionDeprecated step={5} />
    </Stack>
  );
}

function ThresholdRow({
  priority,
  unit,
}: {
  priority: DetectorPriorityLevel.HIGH | DetectorPriorityLevel.MEDIUM;
  unit: string;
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
      <Text variant="muted">{unit}</Text>
    </Flex>
  );
}

export function NewSessionHealthDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: SessionHealthDetector;
}) {
  return (
    <NewDetectorLayout<
      SessionHealthFormData,
      ReturnType<typeof sessionHealthFormDataToEndpointPayload>
    >
      detectorType="session_health"
      draftSchema={SESSION_HEALTH_DRAFT_SCHEMA}
      formDataToEndpointPayload={sessionHealthFormDataToEndpointPayload}
      initialFormData={
        duplicateDetector
          ? sessionHealthSavedDetectorToFormData(duplicateDetector)
          : SESSION_HEALTH_DEFAULT_FORM_DATA
      }
    >
      <SessionHealthDetectorForm />
    </NewDetectorLayout>
  );
}

export function EditExistingSessionHealthDetectorForm({
  detector,
}: {
  detector: SessionHealthDetector;
}) {
  return (
    <EditDetectorLayout
      detector={detector}
      formDataToEndpointPayload={sessionHealthFormDataToEndpointPayload}
      savedDetectorToFormData={sessionHealthSavedDetectorToFormData}
    >
      <SessionHealthDetectorForm />
    </EditDetectorLayout>
  );
}
