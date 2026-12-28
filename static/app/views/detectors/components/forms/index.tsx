import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import type {Detector, DetectorType} from 'sentry/types/workflowEngine/detectors';
import {unreachable} from 'sentry/utils/unreachable';
import {useOrganization} from 'sentry/utils/useOrganization';
import {detectorTypeIsAvailableForCreation} from 'sentry/views/detectors/utils/detectorTypeConfig';

import {EditExistingMetricDetectorForm, NewMetricDetectorForm} from './metric/metric';
import {useDetectorFormContext} from './context';
import {EditExistingCronDetectorForm, NewCronDetectorForm} from './cron';
import {EditExistingErrorDetectorForm, NewErrorDetectorForm} from './error';
import {
  EditExistingFlagGuardrailDetectorForm,
  NewFlagGuardrailDetectorForm,
} from './flagGuardrail';
import {EditExistingPreprodDetectorForm, NewPreprodDetectorForm} from './mobileBuild';
import {
  EditExistingSessionHealthDetectorForm,
  NewSessionHealthDetectorForm,
} from './sessionHealth';
import {EditExistingUptimeDetectorForm, NewUptimeDetectorForm} from './uptime';

function PlaceholderForm() {
  return (
    <Stack flex={1}>
      <Layout.Body>
        <Layout.Main width="full">
          <LoadingError message={t('This monitor type can not be created')} />
        </Layout.Main>
      </Layout.Body>
    </Stack>
  );
}

export function NewDetectorForm({detectorType}: {detectorType: DetectorType}) {
  const organization = useOrganization();
  const {duplicateDetector} = useDetectorFormContext();

  const detectorCopy = duplicateDetector
    ? {...duplicateDetector, name: t('%s (Copy)', duplicateDetector.name)}
    : undefined;

  switch (detectorType) {
    case 'metric_issue':
      return (
        <NewMetricDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'metric_issue' ? detectorCopy : undefined
          }
        />
      );
    case 'uptime_domain_failure':
      return (
        <NewUptimeDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'uptime_domain_failure' ? detectorCopy : undefined
          }
        />
      );
    case 'error':
      return <NewErrorDetectorForm />;
    case 'monitor_check_in_failure':
      return (
        <NewCronDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'monitor_check_in_failure' ? detectorCopy : undefined
          }
        />
      );
    case 'issue_stream':
      return <PlaceholderForm />;
    case 'preprod_size_analysis':
      if (!detectorTypeIsAvailableForCreation(detectorType, organization)) {
        return <PlaceholderForm />;
      }
      return (
        <NewPreprodDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'preprod_size_analysis' ? detectorCopy : undefined
          }
        />
      );
    case 'session_health':
      if (!detectorTypeIsAvailableForCreation(detectorType, organization)) {
        return <PlaceholderForm />;
      }
      return (
        <NewSessionHealthDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'session_health' ? detectorCopy : undefined
          }
        />
      );
    case 'flag_rollout_guardrail':
      if (!detectorTypeIsAvailableForCreation(detectorType, organization)) {
        return <PlaceholderForm />;
      }
      return (
        <NewFlagGuardrailDetectorForm
          duplicateDetector={
            detectorCopy?.type === 'flag_rollout_guardrail' ? detectorCopy : undefined
          }
        />
      );
    default:
      unreachable(detectorType);
      return <PlaceholderForm />;
  }
}

export function EditExistingDetectorForm({
  detector,
  project,
}: {
  detector: Detector;
  project: Project;
}) {
  const detectorType = detector.type;
  switch (detectorType) {
    case 'metric_issue':
      return <EditExistingMetricDetectorForm detector={detector} />;
    case 'uptime_domain_failure':
      return <EditExistingUptimeDetectorForm detector={detector} />;
    case 'error':
      return <EditExistingErrorDetectorForm detector={detector} project={project} />;
    case 'monitor_check_in_failure':
      return <EditExistingCronDetectorForm detector={detector} />;
    case 'issue_stream':
      return (
        <Alert.Container>
          <Alert variant="danger">{t('Issue stream monitors can not be edited.')}</Alert>
        </Alert.Container>
      );
    case 'preprod_size_analysis':
      return <EditExistingPreprodDetectorForm detector={detector} />;
    case 'session_health':
      return <EditExistingSessionHealthDetectorForm detector={detector} />;
    case 'flag_rollout_guardrail':
      return <EditExistingFlagGuardrailDetectorForm detector={detector} />;
    default:
      unreachable(detectorType);
      return <PlaceholderForm />;
  }
}
