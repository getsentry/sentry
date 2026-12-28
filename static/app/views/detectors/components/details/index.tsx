import {Alert} from '@sentry/scraps/alert';

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {unreachable} from 'sentry/utils/unreachable';
import {detectorToLLMContext} from 'sentry/views/detectors/utils/detectorLLMContext';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {CronDetectorDetails} from './cron';
import {ErrorDetectorDetails} from './error';
import {FallbackDetectorDetails} from './fallback';
import {FlagGuardrailDetectorDetails} from './flagGuardrail';
import {MetricDetectorDetails} from './metric';
import {MobileBuildDetectorDetails} from './mobileBuild';
import {SessionHealthDetectorDetails} from './sessionHealth';
import {UptimeDetectorDetails} from './uptime';

type DetectorDetailsContentProps = {detector: Detector; project: Project};

/**
 * Only the facts the node's own data cannot state. The monitor's type and
 * settings are reported as fields, so they are not restated here.
 */
const CONTEXT_HINT =
  'Sentry monitor detail page, for the one monitor named below. connectedAlertIds are the ' +
  'alerts this monitor notifies through; they are `workflows` in the API. Use search_events ' +
  'or issue search scoped to this project to see what it has actually been firing on.';

function DetectorDetailsContentInner({detector, project}: DetectorDetailsContentProps) {
  useLLMContext({
    contextHint: CONTEXT_HINT,
    ...detectorToLLMContext(detector, project.slug),
  });

  const detectorType = detector.type;
  switch (detectorType) {
    case 'metric_issue':
      // Metric issue detectors do not support time period filters since the interval dictates what time periods are available.
      return <MetricDetectorDetails detector={detector} />;
    case 'uptime_domain_failure':
      return (
        <PageFiltersContainer>
          <UptimeDetectorDetails detector={detector} project={project} />
        </PageFiltersContainer>
      );
    case 'error':
      return (
        <PageFiltersContainer>
          <ErrorDetectorDetails detector={detector} project={project} />
        </PageFiltersContainer>
      );
    case 'monitor_check_in_failure':
      return (
        <PageFiltersContainer shouldForceProject forceProject={project}>
          <CronDetectorDetails detector={detector} project={project} />
        </PageFiltersContainer>
      );
    case 'issue_stream':
      return (
        <Alert.Container>
          <Alert variant="danger">
            {t('Issue stream monitors do not support detail views.')}
          </Alert>
        </Alert.Container>
      );
    case 'preprod_size_analysis':
      return (
        <PageFiltersContainer>
          <MobileBuildDetectorDetails detector={detector} />
        </PageFiltersContainer>
      );
    case 'session_health':
      return (
        <PageFiltersContainer>
          <SessionHealthDetectorDetails detector={detector} />
        </PageFiltersContainer>
      );
    case 'flag_rollout_guardrail':
      return (
        <PageFiltersContainer>
          <FlagGuardrailDetectorDetails detector={detector} />
        </PageFiltersContainer>
      );
    default:
      unreachable(detectorType);
      return (
        <PageFiltersContainer>
          <FallbackDetectorDetails detector={detector} />
        </PageFiltersContainer>
      );
  }
}

export const DetectorDetailsContent = registerLLMContext(
  'monitor-detail',
  DetectorDetailsContentInner
);
