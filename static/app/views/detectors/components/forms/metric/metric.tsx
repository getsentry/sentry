import {Fragment, useEffect} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconWarning} from '@sentry/icons/warning';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Container as LayoutContainer, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink, Link} from '@sentry/scraps/link';
import {Select, type SelectValue} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';
import {Tooltip, type TooltipProps} from '@sentry/scraps/tooltip';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t, tct} from 'sentry/locale';
import {pulse} from 'sentry/styles/animations';
import {PriorityLevel} from 'sentry/types/group';
import {DataConditionType} from 'sentry/types/workflowEngine/dataConditions';
import type {
  Detector,
  MetricDetector,
  MetricDetectorConfig,
} from 'sentry/types/workflowEngine/detectors';
import {generateFieldAsString} from 'sentry/utils/discover/fields';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  AlertRuleSensitivity,
  AlertRuleThresholdType,
} from 'sentry/views/alerts/rules/metric/types';
import {
  TRANSACTIONS_DATASET_DEPRECATION_MESSAGE,
  TransactionsDatasetWarning,
} from 'sentry/views/detectors/components/details/metric/transactionsDatasetWarning';
import {useIsMigratedExtrapolation} from 'sentry/views/detectors/components/details/metric/utils/useIsMigratedExtrapolation';
import {AutomateSection} from 'sentry/views/detectors/components/forms/automateSection';
import {DetectorRadioCards} from 'sentry/views/detectors/components/forms/common/detectorRadioCards';
import {useStepCounter} from 'sentry/views/detectors/components/forms/common/useStepCounter';
import {
  useEditDetectorForm,
  useNewDetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';
import {IssueOwnershipSection} from 'sentry/views/detectors/components/forms/scraps/common/issueOwnershipSection';
import {ProjectEnvironmentSection} from 'sentry/views/detectors/components/forms/scraps/common/projectEnvironmentSection';
import {useDetectorFormProject} from 'sentry/views/detectors/components/forms/scraps/common/useDetectorFormProject';
import {EditDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/editDetectorLayout';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/newDetectorLayout';
import {PriorityDot} from 'sentry/views/detectors/components/priorityDot';
import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';
import {
  getMetricDetectorSuffix,
  getStaticDetectorThresholdPlaceholder,
} from 'sentry/views/detectors/utils/metricDetectorSuffix';
import {canUseMetricsEquationsInAlerts} from 'sentry/views/explore/metrics/metricsFlags';

import {METRIC_DETECTOR_DRAFT_SCHEMA} from './metricDraftConfig';
import {
  metricDetectorFormDataToEndpointPayload,
  metricSavedDetectorToFormData,
} from './metricFormData';
import type {MetricDetectorFormData} from './metricFormFields';
import {
  MetricDetectorFormContext,
  useMetricDetectorForm,
  useMetricDetectorFormField,
} from './metricFormFields';
import {MetricIssuePreview} from './metricIssuePreview';
import {MetricDetectorPreviewChart} from './previewChart';
import {DetectorQueryFilterBuilder} from './queryFilterBuilder';
import {ResolveSection} from './resolveSection';
import {sanitizeDetectorQuery} from './sanitizeDetectorQuery';
import {TemplateSection} from './templateSection';
import {useAutoMetricDetectorName} from './useAutoMetricDetectorName';
import {useDatasetChoices} from './useDatasetChoices';
import {useInitialMetricDetectorFormData} from './useInitialMetricDetectorFormData';
import {useIntervalChoices} from './useIntervalChoices';
import {Visualize} from './visualize';

function MetricDetectorForm() {
  useAutoMetricDetectorName();
  const theme = useTheme();
  const form = useMetricDetectorForm();
  const project = useDetectorFormProject();
  const nextStep = useStepCounter();
  const dataset = useMetricDetectorFormField('dataset');

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.xl}>
      <TransactionsDatasetWarningListener />
      <MigratedAlertWarningListener />
      {/* The classifier that a monitor was created from defines its query. */}
      {dataset === DetectorDataset.CLASSIFIERS ? (
        <Container>
          <FormSection step={nextStep()} title={t('Customize Metric')}>
            <IntervalPicker />
          </FormSection>
        </Container>
      ) : (
        <Fragment>
          <ProjectEnvironmentSection
            form={form}
            fields={{projectId: 'projectId', environment: 'environment'}}
            step={nextStep()}
          />
          <TemplateSection step={nextStep()} />
          <CustomizeMetricSection step={nextStep()} />
        </Fragment>
      )}
      <DetectSection step={nextStep()} />
      <IssueOwnershipSection
        form={form}
        fields={{projectId: 'projectId', description: 'description', owner: 'owner'}}
        step={nextStep()}
      />
      <MetricIssuePreview step={nextStep()} />
      <AutomateSection
        form={form}
        fields={{workflowIds: 'workflowIds'}}
        step={nextStep()}
        project={project}
      />
    </Stack>
  );
}

export function EditExistingMetricDetectorForm({detector}: {detector: Detector}) {
  const metricDetector = detector.type === 'metric_issue' ? detector : undefined;

  const form = useEditDetectorForm({
    detector,
    defaultValues: metricSavedDetectorToFormData(detector),
    formDataToEndpointPayload: metricDetectorFormDataToEndpointPayload,
    mapFormErrors: mapMetricDetectorFormErrors,
  });

  return (
    <MetricDetectorFormContext.Provider value={form}>
      <EditDetectorLayout
        detector={detector}
        form={form}
        previewChart={<MetricDetectorPreviewChart detector={metricDetector} />}
      >
        <MetricDetectorForm />
      </EditDetectorLayout>
    </MetricDetectorFormContext.Provider>
  );
}

export function NewMetricDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: MetricDetector;
}) {
  const initialValues = useInitialMetricDetectorFormData();
  const form = useNewDetectorForm({
    detectorType: 'metric_issue',
    draftSchema: METRIC_DETECTOR_DRAFT_SCHEMA,
    defaultValues: duplicateDetector
      ? metricSavedDetectorToFormData(duplicateDetector)
      : initialValues,
    formDataToEndpointPayload: metricDetectorFormDataToEndpointPayload,
    mapFormErrors: mapMetricDetectorFormErrors,
  });

  return (
    <MetricDetectorFormContext.Provider value={form}>
      <NewDetectorLayout form={form} previewChart={<MetricDetectorPreviewChart />}>
        <MetricDetectorForm />
      </NewDetectorLayout>
    </MetricDetectorFormContext.Provider>
  );
}

function mapMetricDetectorFormErrors(error: Record<string, unknown> | undefined) {
  if (error?.dataSource && typeof error.dataSource === 'object') {
    return {...error, ...error.dataSource};
  }
  if (Array.isArray(error?.dataSources)) {
    return {...error, ...error.dataSources[0]};
  }
  if (error?.dataSources && typeof error.dataSources === 'object') {
    return {...error, ...error.dataSources};
  }
  return error;
}

const DETECTION_TYPE_MAP: Record<
  MetricDetectorConfig['detectionType'],
  {description: string; label: string}
> = {
  static: {
    label: t('Threshold'),
    description: t('Absolute-valued thresholds, for non-seasonal data.'),
  },
  percent: {
    label: t('Change'),
    description: t('Percentage changes over defined time windows.'),
  },
  dynamic: {
    label: t('Dynamic'),
    description: t('Auto-detect anomalies and mean deviation, for seasonal/noisy data.'),
  },
};

function DetectionType() {
  const form = useMetricDetectorForm();
  const dataset = useMetricDetectorFormField('dataset');
  const {supportedDetectionTypes} = getDatasetConfig(dataset);
  const options = supportedDetectionTypes.map(value => ({
    value,
    ...DETECTION_TYPE_MAP[value],
  }));

  return (
    <form.AppField name="detectionType">
      {field => (
        <Fragment>
          <VisuallyHidden>
            <field.Meta.Label>{t('Detection type')}</field.Meta.Label>
          </VisuallyHidden>
          <field.RadioGroup value={field.state.value} onChange={field.handleChange}>
            {({Card}) => <DetectorRadioCards Card={Card} options={options} />}
          </field.RadioGroup>
        </Fragment>
      )}
    </form.AppField>
  );
}

function validateMediumThreshold(
  value: string | undefined,
  {conditionType, highThreshold}: MetricDetectorFormData
) {
  if (!conditionType || !value || !highThreshold) {
    return;
  }

  const medium = Number(value);
  const high = Number(highThreshold);
  if (!Number.isFinite(medium) || !Number.isFinite(high)) {
    return;
  }

  const isAbove = conditionType === DataConditionType.GREATER;
  if (isAbove ? medium >= high : medium <= high) {
    return {
      message: isAbove
        ? t('Medium threshold must be lower than high threshold (%s)', String(high))
        : t('Medium threshold must be higher than high threshold (%s)', String(high)),
    };
  }

  return;
}

const COMPARISON_OPTIONS = [
  {value: 5 * 60, label: t('5 minutes')},
  {value: 15 * 60, label: t('15 minutes')},
  {value: 60 * 60, label: t('1 hour')},
  {value: 24 * 60 * 60, label: t('1 day')},
  {value: 7 * 24 * 60 * 60, label: t('1 week')},
  {value: 30 * 24 * 60 * 60, label: t('1 month')},
];

interface PriorityRowProps {
  aggregate: string;
  detectionType: 'static' | 'percent';
  priority: PriorityLevel;
  showComparisonAgo?: boolean;
}

function PriorityRow({
  priority,
  detectionType,
  aggregate,
  showComparisonAgo,
}: PriorityRowProps) {
  const form = useMetricDetectorForm();
  const conditionType = useMetricDetectorFormField('conditionType');
  const isHigh = priority === 'high';
  const isStatic = detectionType === 'static';
  const conditionOptions: Array<
    SelectValue<NonNullable<MetricDetectorFormData['conditionType']>>
  > = [
    {value: DataConditionType.GREATER, label: isStatic ? t('Above') : t('higher')},
    {value: DataConditionType.LESS, label: isStatic ? t('Below') : t('lower')},
  ];

  const directionField = (
    <LayoutContainer width="16ch">
      {isHigh ? (
        <form.AppField
          name="conditionType"
          validators={{
            onDynamic: z.enum([DataConditionType.GREATER, DataConditionType.LESS]),
          }}
        >
          {field => (
            <field.Select
              aria-label={t('Threshold direction')}
              options={conditionOptions}
              value={field.state.value ?? null}
              onChange={field.handleChange}
            />
          )}
        </form.AppField>
      ) : (
        <Select
          aria-label={t('Threshold direction')}
          options={conditionOptions}
          value={conditionType ?? null}
          disabled
        />
      )}
    </LayoutContainer>
  );

  const thresholdSuffix = getMetricDetectorSuffix(detectionType, aggregate);
  const thresholdField = (
    <LayoutContainer width={isStatic ? '18ch' : '10ch'}>
      <form.AppField
        name={isHigh ? 'highThreshold' : 'mediumThreshold'}
        validators={
          isHigh
            ? {onDynamic: z.string().min(1, t('Enter a high threshold'))}
            : {
                onChangeListenTo: ['highThreshold', 'conditionType'],
                onChange: ({value, fieldApi}) =>
                  validateMediumThreshold(value, fieldApi.form.state.values),
              }
        }
      >
        {field => (
          <field.Input
            type="number"
            aria-label={isHigh ? t('High threshold') : t('Medium threshold')}
            placeholder={
              isStatic ? getStaticDetectorThresholdPlaceholder(aggregate) : '0'
            }
            required={isHigh}
            step="any"
            value={field.state.value ?? ''}
            onChange={field.handleChange}
            trailingItems={
              <Text variant="muted" size="sm">
                {thresholdSuffix}
              </Text>
            }
          />
        )}
      </form.AppField>
    </LayoutContainer>
  );

  return (
    <Flex align="center" gap="md">
      <PriorityDot priority={priority} />
      <LayoutContainer minWidth="120px">
        <Text>
          {isHigh ? t('High priority') : t('Medium priority')}
          {isHigh && <RequiredAsterisk>*</RequiredAsterisk>}
        </Text>
      </LayoutContainer>
      <Flex align="center" gap="md">
        {isStatic ? directionField : thresholdField}
        {isStatic ? thresholdField : directionField}
        {showComparisonAgo && (
          <Fragment>
            <Text>{t('than the previous')}</Text>
            <LayoutContainer width="180px">
              <form.AppField
                name="conditionComparisonAgo"
                validators={{onDynamic: z.number()}}
              >
                {field => (
                  <field.Select
                    aria-label={t('Comparison window')}
                    options={COMPARISON_OPTIONS}
                    value={field.state.value ?? null}
                    onChange={field.handleChange}
                  />
                )}
              </form.AppField>
            </LayoutContainer>
          </Fragment>
        )}
      </Flex>
    </Flex>
  );
}

function IntervalPicker() {
  const form = useMetricDetectorForm();
  const detectionType = useMetricDetectorFormField('detectionType');
  const dataset = useMetricDetectorFormField('dataset');
  const interval = useMetricDetectorFormField('interval');
  const intervalChoices = useIntervalChoices({dataset, detectionType});

  useEffect(() => {
    const firstInterval = intervalChoices[0]?.value;
    if (
      firstInterval !== undefined &&
      !intervalChoices.some(choice => choice.value === interval)
    ) {
      form.setFieldValue('interval', firstInterval);
    }
  }, [form, interval, intervalChoices]);

  return (
    <form.AppField name="interval">
      {field => (
        <field.Layout.Stack
          label={t('Interval')}
          hintText={t('The time period over which to evaluate your metric.')}
          variant="compact"
        >
          <field.Select
            placeholder={t('Interval')}
            options={intervalChoices}
            value={field.state.value}
            onChange={field.handleChange}
            disabled={dataset === DetectorDataset.TRANSACTIONS}
          />
        </field.Layout.Stack>
      )}
    </form.AppField>
  );
}

function CustomizeMetricSection({step}: {step?: number}) {
  const organization = useOrganization();
  const detectionType = useMetricDetectorFormField('detectionType');
  const datasetChoices = useDatasetChoices();
  const form = useMetricDetectorForm();
  const dataset = useMetricDetectorFormField('dataset');
  const query = useMetricDetectorFormField('query');
  const isTransactionsDataset = dataset === DetectorDataset.TRANSACTIONS;

  return (
    <Container>
      <FormSection step={step} title={t('Customize Metric')}>
        <Stack gap="xs">
          <Grid gap="xl" maxWidth="425px" columns="1fr 1fr">
            <form.AppField name="dataset">
              {field => (
                <field.Layout.Stack
                  label={t('Dataset')}
                  hintText={t('This reflects the type of information you want to use.')}
                  variant="compact"
                >
                  <field.Select
                    placeholder={t('Dataset')}
                    options={datasetChoices}
                    value={field.state.value}
                    onChange={newDataset => {
                      const datasetConfig = getDatasetConfig(newDataset);
                      const defaultAggregate = generateFieldAsString(
                        datasetConfig.defaultField
                      );
                      const supportedDetectionTypes =
                        datasetConfig.supportedDetectionTypes;
                      const sanitizedQuery = sanitizeDetectorQuery({
                        dataset: newDataset,
                        query,
                      });

                      form.setFieldValue('aggregateFunction', defaultAggregate);
                      if (!supportedDetectionTypes.includes(detectionType)) {
                        form.setFieldValue(
                          'detectionType',
                          supportedDetectionTypes[0] ?? 'static'
                        );
                      }
                      if (sanitizedQuery !== query) {
                        form.setFieldValue('query', sanitizedQuery);
                      }
                      field.handleChange(newDataset);
                    }}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
            <Tooltip
              aria-label={t('Transaction dataset deprecation')}
              title={TRANSACTIONS_DATASET_DEPRECATION_MESSAGE}
              disabled={!isTransactionsDataset}
            >
              <DisabledSection disabled={isTransactionsDataset}>
                <IntervalPicker />
              </DisabledSection>
            </Tooltip>
          </Grid>
        </Stack>
        <Tooltip
          aria-label={t('Transaction dataset deprecation')}
          title={TRANSACTIONS_DATASET_DEPRECATION_MESSAGE}
          disabled={!isTransactionsDataset}
        >
          <DisabledSection disabled={isTransactionsDataset}>
            <Visualize />
          </DisabledSection>
        </Tooltip>
        {canUseMetricsEquationsInAlerts(organization) &&
        dataset === DetectorDataset.METRICS ? null : (
          <Tooltip
            aria-label={t('Transaction dataset deprecation')}
            title={TRANSACTIONS_DATASET_DEPRECATION_MESSAGE}
            disabled={!isTransactionsDataset}
          >
            <FilterRow disabled={isTransactionsDataset}>
              <DetectorQueryFilterBuilder />
            </FilterRow>
          </Tooltip>
        )}
      </FormSection>
    </Container>
  );
}

function DetectSection({step}: {step?: number}) {
  const form = useMetricDetectorForm();
  const detectionType = useMetricDetectorFormField('detectionType');
  const aggregate = useMetricDetectorFormField('aggregateFunction');
  const dataset = useMetricDetectorFormField('dataset');
  const extrapolationMode = useMetricDetectorFormField('extrapolationMode');

  const showThresholdWarning = useIsMigratedExtrapolation({dataset, extrapolationMode});

  return (
    <Container>
      <FormSection
        step={step}
        title={t('Issue Detection')}
        description={t(
          'This determines the conditions that lead to the creation of an issue or event.'
        )}
        trailingItems={
          showThresholdWarning ? (
            <WarningIcon
              id="thresholds-warning-icon"
              tooltipProps={{
                'aria-label': t('Sampling and thresholds'),
                title: tct(
                  'Your thresholds may need to be adjusted to take into account [samplingLink:sampling].',
                  {
                    samplingLink: (
                      <ExternalLink href="https://docs.sentry.io/product/trace-explorer/#how-sampling-affects-queries-in-trace-explorer" />
                    ),
                  }
                ),
              }}
            />
          ) : undefined
        }
      >
        <DetectionType />
        <Stack>
          {(!detectionType || detectionType === 'static') && (
            <Stack>
              <Stack gap="sm" margin="md 0 sm" paddingTop="lg" borderTopColor="primary">
                <Text bold>{t('Define threshold & set priority')}</Text>
                <Text variant="muted">
                  {t('An issue will be created when query value is:')}
                </Text>
              </Stack>
              <Stack marginTop="md" gap="xl">
                <PriorityRow
                  priority={PriorityLevel.HIGH}
                  detectionType="static"
                  aggregate={aggregate}
                />
                <PriorityRow
                  priority={PriorityLevel.MEDIUM}
                  detectionType="static"
                  aggregate={aggregate}
                />
              </Stack>
            </Stack>
          )}
          {detectionType === 'percent' && (
            <Stack>
              <Stack gap="sm" margin="md 0 sm" paddingTop="lg" borderTopColor="primary">
                <Text bold>{t('Define threshold & set priority')}</Text>
                <Text variant="muted">
                  {t('An issue will be created when query value is:')}
                </Text>
              </Stack>
              <Stack marginTop="md" gap="xl">
                <PriorityRow
                  priority={PriorityLevel.HIGH}
                  detectionType="percent"
                  aggregate={aggregate}
                  showComparisonAgo
                />
                <PriorityRow
                  priority={PriorityLevel.MEDIUM}
                  detectionType="percent"
                  aggregate={aggregate}
                />
              </Stack>
            </Stack>
          )}
          {detectionType === 'dynamic' && (
            <Stack>
              <form.AppField name="sensitivity">
                {field => (
                  <field.Layout.Row
                    required
                    label={t('Level of responsiveness')}
                    hintText={t(
                      'Choose your level of anomaly responsiveness. Higher thresholds means alerts for most anomalies. Lower thresholds means alerts only for larger ones.'
                    )}
                  >
                    <field.Select
                      options={[
                        {value: AlertRuleSensitivity.HIGH, label: t('High')},
                        {value: AlertRuleSensitivity.MEDIUM, label: t('Medium')},
                        {value: AlertRuleSensitivity.LOW, label: t('Low')},
                      ]}
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Row>
                )}
              </form.AppField>
              <form.AppField name="thresholdType">
                {field => (
                  <field.Layout.Row
                    required
                    label={t('Direction of anomaly movement')}
                    hintText={t(
                      'Decide if you want to be alerted to anomalies that are moving above, below, or in both directions in relation to your threshold.'
                    )}
                  >
                    <field.Select
                      options={[
                        {value: AlertRuleThresholdType.ABOVE, label: t('Above')},
                        {
                          value: AlertRuleThresholdType.ABOVE_AND_BELOW,
                          label: t('Above and Below'),
                        },
                        {value: AlertRuleThresholdType.BELOW, label: t('Below')},
                      ]}
                      value={field.state.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Row>
                )}
              </form.AppField>
            </Stack>
          )}
        </Stack>
        {detectionType !== 'dynamic' && (
          <Fragment>
            <Stack gap="sm" margin="md 0 sm" paddingTop="lg" borderTopColor="primary">
              <Text bold>{t('Resolve')}</Text>
            </Stack>
            <ResolveSection />
          </Fragment>
        )}
      </FormSection>
    </Container>
  );
}

function TransactionsDatasetWarningListener() {
  const dataset = useMetricDetectorFormField('dataset');
  if (dataset !== DetectorDataset.TRANSACTIONS) {
    return null;
  }

  return <TransactionsDatasetWarning />;
}

function MigratedAlertWarningListener() {
  const dataset = useMetricDetectorFormField('dataset');
  const extrapolationMode = useMetricDetectorFormField('extrapolationMode');
  const isMigratedExtrapolation = useIsMigratedExtrapolation({
    dataset,
    extrapolationMode,
  });
  const location = useLocation();

  if (isMigratedExtrapolation) {
    return (
      <Alert.Container>
        <Alert variant="info">
          {tct(
            'The thresholds on this chart may look off. This is because, once saved, alerts will now take into account [samplingLink:sampling rate]. Before clicking save, take the time to update your [thresholdsLink:thresholds]. Cancel to continue running this alert in compatibility mode.',
            {
              samplingLink: (
                <ExternalLink href="https://docs.sentry.io/product/trace-explorer/#how-sampling-affects-queries-in-trace-explorer" />
              ),
              thresholdsLink: (
                <Link
                  aria-label="Go to thresholds"
                  preventScrollReset
                  to={{...location, hash: '#thresholds-warning-icon'}}
                  onClick={() => {
                    requestAnimationFrame(() => {
                      document
                        .getElementById('thresholds-warning-icon')
                        ?.scrollIntoView({behavior: 'smooth'});
                    });
                  }}
                />
              ),
            }
          )}
        </Alert>
      </Alert.Container>
    );
  }

  return null;
}

function WarningIcon({id, tooltipProps}: {id: string; tooltipProps?: TooltipProps}) {
  return (
    <Tooltip skipWrapper {...(tooltipProps ?? {title: undefined})}>
      <StyledIconWarning id={id} size="md" variant="warning" />
    </Tooltip>
  );
}

const StyledIconWarning = styled(IconWarning)`
  animation: ${() => pulse(1.15)} 1s ease infinite;
`;

const FilterRow = styled('div')<{disabled: boolean}>`
  ${p => (p.disabled ? 'opacity: 0.6;' : '')}
`;

const DisabledSection = styled('div')<{disabled: boolean}>`
  ${p => (p.disabled ? 'opacity: 0.6;' : '')}
`;

const RequiredAsterisk = styled('span')`
  color: ${p => p.theme.tokens.content.danger};
  margin-left: ${p => p.theme.space['2xs']};
`;
